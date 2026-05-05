---
description: Clone a student's final project repo, install its requirements, run it, and grade against the rubric
argument-hint: <github-repo-url>
---

You are grading a student's final project for a FastAPI course. The repo URL is: $ARGUMENTS

The rubric (all required):
1. `main.py` exists at the repo root (the FastAPI backend)
2. `static/` folder exists at the repo root containing exactly `index.html`, `style.css`, and `script.js`
3. A SQLite database file (`.db` or `.sqlite` / `.sqlite3`) is committed in the repo (already made, not generated at runtime)
4. `main.py` imports and uses `sqlmodel` to interact with the database
5. `main.py` defines FastAPI endpoints (routes) that read/write the database
6. `requirements.txt` exists and includes `fastapi` and `sqlmodel` (extra packages are fine)

## Steps

1. **Clean and clone**. Free port 8000 if held by a prior run, wipe any prior clone and venv, then clone fresh:
   ```bash
   (fuser -k 8000/tcp 2>/dev/null || true); rm -rf /tmp/student-repo /tmp/student-venv && git clone $ARGUMENTS /tmp/student-repo
   ```
   If clone fails, stop and report the error. (Note: do not use `pkill -f uvicorn` — it has misbehaved in some sandboxed shells and broken the chain.)

2. **Inventory the repo**. `ls -la /tmp/student-repo` and `ls -la /tmp/student-repo/static`. Find any committed DB files: `find /tmp/student-repo -maxdepth 3 -type f \( -name '*.db' -o -name '*.sqlite' -o -name '*.sqlite3' \)`.

3. **Read `main.py`** in full. Note imports, SQLModel models, the engine/connection string, and every route.

4. **Read `static/index.html`, `static/style.css`, `static/script.js`** to confirm they exist and to understand what the frontend does.

5. **Check `requirements.txt`**. Read it and confirm both `fastapi` and `sqlmodel` are listed (in any order, with or without version pins). Extra packages are fine — do not flag them. If the file is missing or one of those two is absent, that's a rubric failure — report it and skip to step 8 with launch as ❌.

6. **Build a venv and install the student's requirements**:
   ```bash
   python3 -m venv /tmp/student-venv && /tmp/student-venv/bin/pip install --quiet --disable-pip-version-check -r /tmp/student-repo/requirements.txt && /tmp/student-venv/bin/pip install --quiet uvicorn
   ```
   `uvicorn` is installed unconditionally because students typically don't pin it but we need it to serve the app. If pip fails, cat the error and report it — don't continue.

7. **Launch the app in the background** using the venv's uvicorn, from inside the repo (relative paths for `static/` and the SQLite file depend on cwd):
   ```bash
   cd /tmp/student-repo && /tmp/student-venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 > /tmp/uvicorn.log 2>&1
   ```
   Run with `run_in_background: true`. Then wait ~2 seconds and `curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/`. If you get a 2xx/3xx, give the user `http://localhost:8000`. If HTTP 000 or non-2xx, `cat /tmp/uvicorn.log` and report the actual traceback — do not produce the rubric report until you've explained the failure.

8. **Produce the rubric report** as a markdown table: Requirement | Status (✅/❌) | Notes. Include file:line references. After the table, add a short "Code review" section with exactly three bullets confirming: (a) a SQLite database file is committed in the repo, (b) it is a FastAPI application, (c) `sqlmodel` is used to communicate with the database. Cite file:line for each. No other commentary, bug analysis, or stylistic notes.

9. **Tell the user** the app is at http://localhost:8000. To grade the next student, re-run `/grade <next-url>` — step 1 wipes the prior clone, venv, and uvicorn process.

## Notes

- Do not modify the student's code. Report bugs in the review.
- The venv is rebuilt every run — that's fine, it's fast and keeps students isolated.
- If `requirements.txt` is missing entirely, treat rubric item 6 as ❌ and skip the launch.
