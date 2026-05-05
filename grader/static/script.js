const studentList = document.getElementById("student-list");
const statusEl = document.getElementById("status");
const reportEl = document.getElementById("report");
const reportTitle = document.getElementById("report-title");
const reviewEl = document.getElementById("review");
const rubricBody = document.querySelector("#rubric tbody");
const appPane = document.getElementById("app-pane");
const logEl = document.getElementById("log");
const reloadBtn = document.getElementById("reload");
const stopBtn = document.getElementById("stop");

let activeBtn = null;

function setStatus(text, kind = "") {
  statusEl.textContent = text;
  statusEl.className = "status " + kind;
}

async function loadStudents() {
  studentList.innerHTML = "";
  let students = [];
  try {
    const r = await fetch("/api/students");
    students = await r.json();
  } catch (e) {
    setStatus("Failed to load students.txt: " + e, "error");
    return;
  }
  if (!students.length) {
    studentList.innerHTML =
      '<li style="color:var(--muted); font-size:12px; padding:6px;">' +
      "students.txt is empty or missing. Add one URL per line at the repo root." +
      "</li>";
    return;
  }
  for (const s of students) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.innerHTML =
      `<span>${escapeHtml(s.name)}</span><span class="url">${escapeHtml(s.url)}</span>`;
    btn.onclick = () => grade(s, btn);
    li.appendChild(btn);
    studentList.appendChild(li);
  }
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );
}

async function grade(student, btn) {
  if (activeBtn) activeBtn.classList.remove("active");
  btn.classList.add("active");
  activeBtn = btn;

  reportEl.classList.add("hidden");
  setStatus(`Grading ${student.name}: cloning, installing, launching...`, "working");

  let data;
  try {
    const r = await fetch("/api/grade", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: student.url }),
    });
    data = await r.json();
  } catch (e) {
    setStatus("Request failed: " + e, "error");
    return;
  }

  if (!data.ok) {
    setStatus(`Failed at stage: ${data.stage}`, "error");
    logEl.textContent = data.log || "";
    reportTitle.textContent = student.name;
    reportEl.classList.remove("hidden");
    return;
  }

  reportTitle.textContent = student.name + " — " + student.url;
  renderReview(data.review);
  renderRubric(data.rubric);
  renderApp(data.app_url, data.launch_error);
  logEl.textContent = data.log || "";
  reportEl.classList.remove("hidden");

  if (data.app_url) {
    setStatus(`Running at ${data.app_url}`, "ok");
  } else if (data.launch_error) {
    setStatus("App did not launch: " + data.launch_error, "error");
  } else {
    setStatus("Rubric checked (app not launched).", "");
  }
}

function renderReview(review) {
  reviewEl.innerHTML = "";
  for (const r of review) {
    const li = document.createElement("li");
    li.className = r.ok ? "ok" : "bad";
    li.innerHTML =
      `<div class="label">${r.ok ? "✅" : "❌"} ${escapeHtml(r.label)}</div>` +
      `<div class="detail">${escapeHtml(r.detail)}</div>`;
    reviewEl.appendChild(li);
  }
}

function renderRubric(items) {
  rubricBody.innerHTML = "";
  for (const it of items) {
    const tr = document.createElement("tr");
    tr.innerHTML =
      `<td>${escapeHtml(it.requirement)}</td>` +
      `<td><span class="status-pill ${it.ok ? "ok" : "bad"}">` +
      `${it.ok ? "✅ pass" : "❌ fail"}</span></td>` +
      `<td>${escapeHtml(it.notes)}</td>`;
    rubricBody.appendChild(tr);
  }
}

function renderApp(url, launchError) {
  appPane.innerHTML = "";
  if (!url) {
    const ph = document.createElement("div");
    ph.className = "placeholder";
    ph.textContent = launchError ? "App did not launch — see log." : "No app URL.";
    appPane.appendChild(ph);
    return;
  }
  // Build a same-host URL so codespaces port-forwarding works.
  // window.location.host gives us the dashboard's forwarded host; replace 8001 → 8000.
  const host = window.location.host;
  const studentHost = host.replace(/8001/, "8000");
  const proto = window.location.protocol;
  const studentUrl = host === "localhost:8001"
    ? "http://localhost:8000"
    : `${proto}//${studentHost}`;

  const wrap = document.createElement("div");
  wrap.className = "app-launch";
  wrap.innerHTML =
    `<div class="app-launch-text">Student app is running on port 8000.</div>` +
    `<a class="app-launch-btn" href="${escapeHtml(studentUrl)}" target="_blank" rel="noopener">` +
    `Open student app ↗</a>` +
    `<div class="app-launch-url">${escapeHtml(studentUrl)}</div>`;
  appPane.appendChild(wrap);
}

reloadBtn.onclick = loadStudents;
stopBtn.onclick = async () => {
  await fetch("/api/stop", { method: "POST" });
  appPane.innerHTML = "";
  setStatus("Stopped.", "");
};

loadStudents();
