import re
import shutil
import signal
import subprocess
import time
import urllib.request
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

REPO_ROOT = Path(__file__).resolve().parent.parent
STUDENTS_FILE = REPO_ROOT / "students.txt"
STATIC_DIR = Path(__file__).resolve().parent / "static"

STUDENT_REPO = Path("/tmp/student-repo")
STUDENT_VENV = Path("/tmp/student-venv")
UVICORN_LOG = Path("/tmp/uvicorn.log")
STUDENT_PORT = 8000

app = FastAPI()
_student_proc: subprocess.Popen | None = None


def _stop_student():
    """Terminate the previously launched student app, if any."""
    global _student_proc
    if _student_proc and _student_proc.poll() is None:
        try:
            _student_proc.terminate()
            _student_proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            _student_proc.kill()
        except Exception:
            pass
    _student_proc = None
    subprocess.run(
        ["fuser", "-k", f"{STUDENT_PORT}/tcp"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def _read_students():
    if not STUDENTS_FILE.exists():
        return []
    out = []
    for raw in STUDENTS_FILE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "," in line:
            name, url = [s.strip() for s in line.split(",", 1)]
        else:
            url = line
            name = url.rstrip("/").split("/")[-1]
        out.append({"name": name, "url": url})
    return out


def _run(cmd, cwd=None, timeout=180):
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _check_rubric(repo: Path):
    """Mechanical rubric checks. Returns (items, summary) where items is a
    list of {requirement, ok, notes} dicts and summary captures the three
    code-review bullets."""
    items = []

    main_py = repo / "main.py"
    items.append({
        "requirement": "main.py at repo root",
        "ok": main_py.is_file(),
        "notes": "main.py" if main_py.is_file() else "missing",
    })

    static_dir = repo / "static"
    needed = ["index.html", "style.css", "script.js"]
    present = [n for n in needed if (static_dir / n).is_file()] if static_dir.is_dir() else []
    items.append({
        "requirement": "static/ contains index.html, style.css, script.js",
        "ok": len(present) == 3,
        "notes": (
            "all present" if len(present) == 3
            else f"missing: {', '.join(n for n in needed if n not in present)}"
        ),
    })

    db_files = []
    if repo.exists():
        for ext in ("*.db", "*.sqlite", "*.sqlite3"):
            db_files.extend(p for p in repo.rglob(ext) if ".git" not in p.parts)
    items.append({
        "requirement": "Committed SQLite database file",
        "ok": bool(db_files),
        "notes": ", ".join(p.relative_to(repo).as_posix() for p in db_files) or "none found",
    })

    main_text = main_py.read_text() if main_py.is_file() else ""
    other_py = ""
    for p in repo.glob("*.py"):
        if p.name != "main.py":
            try:
                other_py += "\n" + p.read_text()
            except Exception:
                pass
    combined = main_text + "\n" + other_py

    sqlmodel_imported = bool(re.search(r"^\s*(from\s+sqlmodel|import\s+sqlmodel)", combined, re.M))
    sqlmodel_used = sqlmodel_imported and bool(
        re.search(r"\b(Session|select|SQLModel|create_engine)\b", combined)
    )
    items.append({
        "requirement": "sqlmodel imported and used in main.py",
        "ok": sqlmodel_used,
        "notes": (
            "imports sqlmodel + uses Session/select/SQLModel"
            if sqlmodel_used
            else ("imports sqlmodel but no Session/select/SQLModel usage"
                  if sqlmodel_imported else "no sqlmodel import")
        ),
    })

    fastapi_app = bool(re.search(r"FastAPI\s*\(", main_text))
    routes = re.findall(r"@\w+\.(get|post|put|delete|patch)\s*\(", main_text)
    items.append({
        "requirement": "FastAPI app with routes that touch the DB",
        "ok": fastapi_app and len(routes) > 0,
        "notes": (
            f"FastAPI() + {len(routes)} route(s)" if fastapi_app and routes
            else "FastAPI() but no routes" if fastapi_app
            else "no FastAPI() instance"
        ),
    })

    req_file = repo / "requirements.txt"
    req_text = req_file.read_text().lower() if req_file.is_file() else ""
    has_fastapi = "fastapi" in req_text
    has_sqlmodel = "sqlmodel" in req_text
    items.append({
        "requirement": "requirements.txt includes fastapi and sqlmodel",
        "ok": req_file.is_file() and has_fastapi and has_sqlmodel,
        "notes": (
            "ok" if req_file.is_file() and has_fastapi and has_sqlmodel
            else "missing requirements.txt" if not req_file.is_file()
            else f"missing: {', '.join(p for p, v in [('fastapi', has_fastapi), ('sqlmodel', has_sqlmodel)] if not v)}"
        ),
    })

    review = [
        {
            "label": "SQLite database committed in repo",
            "ok": bool(db_files),
            "detail": ", ".join(p.relative_to(repo).as_posix() for p in db_files) or "no .db / .sqlite file found",
        },
        {
            "label": "FastAPI application",
            "ok": fastapi_app and len(routes) > 0,
            "detail": (
                f"FastAPI() instance with {len(routes)} route decorator(s) in main.py"
                if fastapi_app and routes else "main.py does not look like a FastAPI app"
            ),
        },
        {
            "label": "sqlmodel used to communicate with the database",
            "ok": sqlmodel_used,
            "detail": (
                "main.py (or sibling module) imports sqlmodel and uses Session/select/SQLModel"
                if sqlmodel_used else "no sqlmodel-based DB access detected"
            ),
        },
    ]

    return items, review


class GradeRequest(BaseModel):
    url: str


@app.get("/api/students")
def list_students():
    return _read_students()


@app.post("/api/stop")
def stop():
    _stop_student()
    return {"stopped": True}


@app.post("/api/grade")
def grade(req: GradeRequest):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="missing url")

    log = []

    _stop_student()
    if STUDENT_REPO.exists():
        shutil.rmtree(STUDENT_REPO, ignore_errors=True)
    if STUDENT_VENV.exists():
        shutil.rmtree(STUDENT_VENV, ignore_errors=True)

    clone = _run(["git", "clone", url, str(STUDENT_REPO)], timeout=120)
    log.append(f"$ git clone {url}\n{clone.stdout}{clone.stderr}")
    if clone.returncode != 0:
        return {
            "ok": False,
            "stage": "clone",
            "log": "\n".join(log),
            "rubric": [],
            "review": [],
            "app_url": None,
        }

    items, review = _check_rubric(STUDENT_REPO)

    req_file = STUDENT_REPO / "requirements.txt"
    main_py = STUDENT_REPO / "main.py"
    app_url = None
    launch_error = None
    missing = []
    if not main_py.is_file():
        missing.append("main.py")
    if not req_file.is_file():
        missing.append("requirements.txt")
    can_launch = not missing
    if missing:
        launch_error = f"cannot launch — missing {', '.join(missing)}"

    if can_launch:
        venv_create = _run(["python3", "-m", "venv", str(STUDENT_VENV)], timeout=60)
        log.append(f"$ python3 -m venv\n{venv_create.stdout}{venv_create.stderr}")
        if venv_create.returncode != 0:
            launch_error = "venv creation failed"
        else:
            pip = STUDENT_VENV / "bin" / "pip"
            install = _run(
                [str(pip), "install", "--quiet", "--disable-pip-version-check",
                 "-r", str(req_file)],
                timeout=300,
            )
            log.append(f"$ pip install -r requirements.txt\n{install.stdout}{install.stderr}")
            if install.returncode != 0:
                launch_error = "pip install failed"
            else:
                _run([str(pip), "install", "--quiet", "uvicorn"], timeout=120)
                global _student_proc
                _student_proc = subprocess.Popen(
                    [
                        str(STUDENT_VENV / "bin" / "uvicorn"),
                        "main:app",
                        "--host", "0.0.0.0",
                        "--port", str(STUDENT_PORT),
                    ],
                    cwd=str(STUDENT_REPO),
                    stdout=open(UVICORN_LOG, "w"),
                    stderr=subprocess.STDOUT,
                    preexec_fn=getattr(__import__("os"), "setsid", None),
                )
                # poll for readiness
                ready = False
                for _ in range(20):
                    time.sleep(0.3)
                    if _student_proc.poll() is not None:
                        break
                    try:
                        with urllib.request.urlopen(
                            f"http://localhost:{STUDENT_PORT}/", timeout=1
                        ) as r:
                            if r.status < 500:
                                ready = True
                                break
                    except Exception:
                        continue
                if ready:
                    app_url = f"http://localhost:{STUDENT_PORT}"
                else:
                    try:
                        log.append("--- uvicorn.log ---\n" + UVICORN_LOG.read_text())
                    except Exception:
                        pass
                    launch_error = "app did not respond on port 8000 (see log)"
                    _stop_student()

    return {
        "ok": True,
        "stage": "done",
        "rubric": items,
        "review": review,
        "app_url": app_url,
        "launch_error": launch_error,
        "log": "\n".join(log),
    }


@app.get("/")
def root():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
