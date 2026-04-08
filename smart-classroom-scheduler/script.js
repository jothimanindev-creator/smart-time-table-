const API_BASE = "http://localhost:5000/api";
const STORAGE_SCHEDULER_DRAFT = "adminSchedulerDraft";
const STORAGE_ADMIN_CREATE = "adminCreateSession";
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

async function apiPost(path, payload) {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.message || "Request failed");
  }
  return data;
}

async function apiGet(path) {
  const response = await fetch(`${API_BASE}${path}`);
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.message || "Request failed");
  }
  return data;
}

function parseCsv(input) {
  return input
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function parseSubjects(input) {
  return parseCsv(input).map((item) => {
    const [name, count] = item.split(":").map((part) => part.trim());
    return { name, periodsPerWeek: Number(count || 0) };
  }).filter((s) => s.name && s.periodsPerWeek > 0);
}

function parseFaculties(input) {
  return parseCsv(input).map((item) => {
    const [name, subject] = item.split("-").map((part) => part.trim());
    return { name, subject };
  }).filter((f) => f.name && f.subject);
}

function setMessage(element, text, type) {
  if (!element) return;
  element.textContent = text;
  element.className = "message";
  if (type) {
    element.classList.add(type);
  }
}

function requireRole(expectedRoles, loginRedirect = "index.html") {
  const role = localStorage.getItem("schedulerRole");
  const token = localStorage.getItem("schedulerAuth");
  if (!token || !role || !expectedRoles.includes(role)) {
    window.location.href = loginRedirect;
    return null;
  }
  return role;
}

function wireAdminLogout() {
  const btn = document.getElementById("adminLogoutBtn");
  if (!btn) return;
  btn.addEventListener("click", (e) => {
    e.preventDefault();
    localStorage.removeItem("schedulerAuth");
    localStorage.removeItem("schedulerRole");
    localStorage.removeItem("schedulerUsername");
    sessionStorage.removeItem(STORAGE_ADMIN_CREATE);
    window.location.href = "admin-login.html";
  });
}

function getAdminCreateSession() {
  try {
    const raw = sessionStorage.getItem(STORAGE_ADMIN_CREATE);
    if (!raw) return null;
    const o = JSON.parse(raw);
    if (o && o.username && o.password) return o;
  } catch {
    /* ignore */
  }
  return null;
}

function setAdminCreateSession(username, password) {
  sessionStorage.setItem(STORAGE_ADMIN_CREATE, JSON.stringify({ username, password }));
}

function clearAdminCreateSession() {
  sessionStorage.removeItem(STORAGE_ADMIN_CREATE);
}

/* ---------- Admin login page ---------- */
const adminLoginForm = document.getElementById("adminLoginForm");
if (adminLoginForm) {
  const setupAdminForm = document.getElementById("setupAdminForm");
  const setupAdminMessage = document.getElementById("setupAdminMessage");
  const recreateAdminForm = document.getElementById("recreateAdminForm");
  const recreateAdminMessage = document.getElementById("recreateAdminMessage");

  (async () => {
    if (!setupAdminForm) return;
    try {
      const status = await apiGet("/auth/status");
      if (status.adminConfigured) {
        setupAdminForm.style.display = "none";
        setMessage(setupAdminMessage, "Admin already exists. Login above.", "");
      }
    } catch (error) {
      setMessage(setupAdminMessage, "Could not reach backend. Run: python backend/server.py", "bad");
    }
  })();

  adminLoginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const userError = document.getElementById("userError");
    const passError = document.getElementById("passError");
    const loginMessage = document.getElementById("loginMessage");
    userError.textContent = "";
    passError.textContent = "";
    setMessage(loginMessage, "", "");

    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value.trim();
    if (!username) userError.textContent = "Username required.";
    if (!password) passError.textContent = "Password required.";
    if (!username || !password) {
      setMessage(loginMessage, "Fix the errors above.", "bad");
      return;
    }

    try {
      const result = await apiPost("/auth/login", { username, password, role: "admin" });
      localStorage.setItem("schedulerAuth", result.token);
      localStorage.setItem("schedulerRole", result.role);
      localStorage.setItem("schedulerUsername", result.username);
      // Used by Admin Step 1 bulk account creation (so no extra "verify once" is needed).
      setAdminCreateSession(username, password);
      setMessage(loginMessage, "Success. Opening admin step 1…", "ok");
      setTimeout(() => {
        window.location.href = "admin-step1.html";
      }, 500);
    } catch (error) {
      setMessage(loginMessage, error.message, "bad");
    }
  });

  setupAdminForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const username = document.getElementById("setupAdminUsername").value.trim();
    const password = document.getElementById("setupAdminPassword").value.trim();
    if (!username || !password) {
      setMessage(setupAdminMessage, "Enter username and password.", "bad");
      return;
    }
    try {
      const result = await apiPost("/auth/setup-admin", { username, password });
      setMessage(setupAdminMessage, result.message, "ok");
      setupAdminForm.reset();
    } catch (error) {
      setMessage(setupAdminMessage, error.message, "bad");
    }
  });

  recreateAdminForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const recoveryKey = document.getElementById("recoveryKey").value.trim();
    const username = document.getElementById("recreateAdminUsername").value.trim();
    const password = document.getElementById("recreateAdminPassword").value.trim();
    if (!recoveryKey || !username || !password) {
      setMessage(recreateAdminMessage, "Fill all fields. Key: SMART-RESET-2026", "bad");
      return;
    }
    try {
      const result = await apiPost("/auth/recreate-admin", { recoveryKey, username, password });
      setMessage(recreateAdminMessage, result.message, "ok");
      recreateAdminForm.reset();
    } catch (error) {
      setMessage(recreateAdminMessage, error.message, "bad");
    }
  });
}

function wireSimpleLogin(formId, role, redirectPage) {
  const form = document.getElementById(formId);
  if (!form) return;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const userError = document.getElementById("userError");
    const passError = document.getElementById("passError");
    const loginMessage = document.getElementById("loginMessage");
    userError.textContent = "";
    passError.textContent = "";
    setMessage(loginMessage, "", "");

    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value.trim();
    if (!username) userError.textContent = "Username required.";
    if (!password) passError.textContent = "Password required.";
    if (!username || !password) {
      setMessage(loginMessage, "Fix the errors above.", "bad");
      return;
    }

    try {
      const result = await apiPost("/auth/login", { username, password, role });
      localStorage.setItem("schedulerAuth", result.token);
      localStorage.setItem("schedulerRole", result.role);
      localStorage.setItem("schedulerUsername", result.username);
      setMessage(loginMessage, "Success. Opening portal…", "ok");
      setTimeout(() => {
        window.location.href = redirectPage;
      }, 500);
    } catch (error) {
      setMessage(loginMessage, error.message, "bad");
    }
  });
}

wireSimpleLogin("facultyLoginForm", "faculty", "faculty.html");
wireSimpleLogin("studentLoginForm", "student", "student.html");

const legacyLoginForm = document.getElementById("loginForm");
if (legacyLoginForm && !adminLoginForm) {
  legacyLoginForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const username = document.getElementById("username").value.trim();
    const password = document.getElementById("password").value.trim();
    const role = document.getElementById("role")?.value || "admin";
    const loginMessage = document.getElementById("loginMessage");
    try {
      const result = await apiPost("/auth/login", { username, password, role });
      localStorage.setItem("schedulerAuth", result.token);
      localStorage.setItem("schedulerRole", result.role);
      localStorage.setItem("schedulerUsername", result.username);
      const map = { admin: "admin-step1.html", faculty: "faculty.html", student: "student.html" };
      window.location.href = map[result.role] || "index.html";
    } catch (error) {
      setMessage(loginMessage, error.message, "bad");
    }
  });
}

/* ---------- Admin Step 1: one-time verify + bulk create ---------- */
const createUserForm = document.getElementById("createUserForm");
if (createUserForm) {
  requireRole(["admin"], "admin-login.html");
  wireAdminLogout();

  const bulkPanel = document.getElementById("bulkCreatePanel");
  const createUserMessage = document.getElementById("createUserMessage");
  const roleFacultyFields = document.getElementById("roleFacultyFields");
  const roleStudentFields = document.getElementById("roleStudentFields");

  function showUnlocked() {
    bulkPanel?.classList.remove("hidden");
  }

  function showLocked() {
    bulkPanel?.classList.add("hidden");
    setMessage(createUserMessage, "Admin login first.", "bad");
  }

  function syncRoleFields() {
    const role = document.getElementById("newRole")?.value;
    const isFaculty = role === "faculty";
    const isStudent = role === "student";

    if (roleFacultyFields) roleFacultyFields.classList.toggle("hidden", !isFaculty);
    if (roleStudentFields) roleStudentFields.classList.toggle("hidden", !isStudent);
  }

  const existing = getAdminCreateSession();
  if (existing) {
    showUnlocked();
  } else {
    showLocked();
  }

  syncRoleFields();
  document.getElementById("newRole")?.addEventListener("change", () => {
    syncRoleFields();
  });

  createUserForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const sess = getAdminCreateSession();
    if (!sess) {
      showLocked();
      return;
    }
    const newRole = document.getElementById("newRole").value.trim();
    const newUsername = document.getElementById("newUsername").value.trim();
    const newPassword = document.getElementById("newPassword").value.trim();

    const payload = { adminUsername: sess.username, adminPasskey: sess.password, newRole, newUsername, newPassword };
    if (newRole === "faculty") {
      const newFacultyName = document.getElementById("newFacultyName").value.trim();
      const newFacultySubjects = document.getElementById("newFacultySubjects").value.trim();
      if (!newFacultyName || !newFacultySubjects) {
        setMessage(createUserMessage, "Enter faculty name and subjects.", "bad");
        return;
      }
      payload.newDisplayName = newFacultyName;
      payload.subjects = newFacultySubjects; // comma separated, backend will parse
    } else if (newRole === "student") {
      const newStudentBatch = document.getElementById("newStudentBatch").value.trim();
      if (!newStudentBatch) {
        setMessage(createUserMessage, "Enter student batch.", "bad");
        return;
      }
      payload.batch = newStudentBatch;
    }

    if (!newUsername || !newPassword) {
      setMessage(createUserMessage, "Fill new username and password.", "bad");
      return;
    }
    try {
      const result = await apiPost("/auth/create-user", payload);
      setMessage(createUserMessage, result.message, "ok");
      createUserForm.reset();
      syncRoleFields();
    } catch (error) {
      setMessage(createUserMessage, error.message, "bad");
    }
  });
}

/* ---------- Admin Step 2 ---------- */
const timetableDataForm = document.getElementById("timetableDataForm");
if (timetableDataForm && !document.getElementById("verifyAdminOnceBtn")) {
  requireRole(["admin"], "admin-login.html");
  wireAdminLogout();

  const timetableDataMessage = document.getElementById("timetableDataMessage");
  const intervalBreakCountEl = document.getElementById("intervalBreakCount");
  const intervalBreaksWrapEl = document.getElementById("intervalBreaksWrap");
  const lunchBreakEnabledEl = document.getElementById("lunchBreakEnabled");
  const lunchBreakStartEl = document.getElementById("lunchBreakStart");
  const lunchBreakEndEl = document.getElementById("lunchBreakEnd");

  function renderIntervalBreakInputs(count, breaks = []) {
    if (!intervalBreaksWrapEl) return;
    const n = Math.max(0, Math.min(Number(count || 0), 5));
    intervalBreaksWrapEl.innerHTML = "";
    for (let i = 0; i < n; i += 1) {
      const startId = `intervalBreakStart_${i}`;
      const endId = `intervalBreakEnd_${i}`;
      const row = document.createElement("div");
      row.innerHTML = `
        <label for="${startId}">Interval ${i + 1} start</label>
        <input id="${startId}" type="time" value="${breaks[i]?.startTime || ""}">
        <label for="${endId}">Interval ${i + 1} end</label>
        <input id="${endId}" type="time" value="${breaks[i]?.endTime || ""}">
      `;
      intervalBreaksWrapEl.appendChild(row);
    }
  }

  function readIntervalBreaksFromForm() {
    const count = Math.max(0, Math.min(Number(intervalBreakCountEl?.value || 0), 5));
    const values = [];
    for (let i = 0; i < count; i += 1) {
      const start = document.getElementById(`intervalBreakStart_${i}`)?.value || "";
      const end = document.getElementById(`intervalBreakEnd_${i}`)?.value || "";
      if (start && end) {
        values.push({ startTime: start, endTime: end });
      }
    }
    return values;
  }
  try {
    const raw = sessionStorage.getItem(STORAGE_SCHEDULER_DRAFT);
    if (raw) {
      const d = JSON.parse(raw);
      if (d.classrooms) document.getElementById("classrooms").value = d.classrooms;
      if (d.batches) document.getElementById("batches").value = d.batches;
      if (d.subjects) document.getElementById("subjects").value = d.subjects;
      if (d.faculties) document.getElementById("faculties").value = d.faculties;
      if (d.maxClassesPerDay != null) document.getElementById("maxClassesPerDay").value = d.maxClassesPerDay;
      if (d.periodsPerDay != null) document.getElementById("periodsPerDay").value = d.periodsPerDay;
      if (d.periodStartTime) document.getElementById("periodStartTime").value = d.periodStartTime;
      if (d.periodDurationMinutes != null) {
        document.getElementById("periodDurationMinutes").value = d.periodDurationMinutes;
      }
      if (d.intervalBreakCount != null && intervalBreakCountEl) {
        intervalBreakCountEl.value = String(d.intervalBreakCount);
      }
      if (lunchBreakEnabledEl) {
        lunchBreakEnabledEl.value = d.lunchBreak?.enabled ? "yes" : "no";
      }
      if (lunchBreakStartEl && d.lunchBreak?.startTime) {
        lunchBreakStartEl.value = d.lunchBreak.startTime;
      }
      if (lunchBreakEndEl && d.lunchBreak?.endTime) {
        lunchBreakEndEl.value = d.lunchBreak.endTime;
      }
      renderIntervalBreakInputs(
        Number(d.intervalBreakCount || d.intervalBreaks?.length || 0),
        Array.isArray(d.intervalBreaks) ? d.intervalBreaks : []
      );
    }
  } catch {
    /* ignore */
  }
  renderIntervalBreakInputs(Number(intervalBreakCountEl?.value || 0), []);
  intervalBreakCountEl?.addEventListener("change", () => {
    renderIntervalBreakInputs(Number(intervalBreakCountEl.value || 0), readIntervalBreaksFromForm());
  });

  timetableDataForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const intervalBreaks = readIntervalBreaksFromForm();
    const lunchEnabled = (lunchBreakEnabledEl?.value || "no") === "yes";
    const draft = {
      classrooms: document.getElementById("classrooms").value.trim(),
      batches: document.getElementById("batches").value.trim(),
      subjects: document.getElementById("subjects").value.trim(),
      faculties: document.getElementById("faculties").value.trim(),
      maxClassesPerDay: document.getElementById("maxClassesPerDay").value,
      periodsPerDay: document.getElementById("periodsPerDay").value,
      periodStartTime: document.getElementById("periodStartTime").value || "09:00",
      periodDurationMinutes: document.getElementById("periodDurationMinutes").value || "50",
      intervalBreakCount: Number(intervalBreakCountEl?.value || 0),
      intervalBreaks,
      lunchBreak: {
        enabled: lunchEnabled,
        startTime: lunchBreakStartEl?.value || "",
        endTime: lunchBreakEndEl?.value || ""
      }
    };
    if (!draft.classrooms || !draft.batches || !draft.subjects) {
      setMessage(timetableDataMessage, "Fill classrooms, batches, and subjects.", "bad");
      return;
    }
    sessionStorage.setItem(STORAGE_SCHEDULER_DRAFT, JSON.stringify(draft));
    setMessage(timetableDataMessage, "Saved. Opening step 3…", "ok");
    setTimeout(() => {
      window.location.href = "admin-step3.html";
    }, 400);
  });
}

/* ---------- Admin Step 3 ---------- */
const draftSummaryEl = document.getElementById("draftSummary");
const schedulerForm = document.getElementById("schedulerForm");
if (draftSummaryEl && schedulerForm) {
  requireRole(["admin"], "admin-login.html");
  wireAdminLogout();

  const generatorMessage = document.getElementById("generatorMessage");
  const optionsContainer = document.getElementById("optionsContainer");
  const tableWrap = document.getElementById("tableWrap");
  const approveBtn = document.getElementById("approveBtn");
  const approveMessage = document.getElementById("approveMessage");
  const refreshRequestsBtn = document.getElementById("refreshRequestsBtn");
  const requestsWrap = document.getElementById("requestsWrap");
  const requestsMessage = document.getElementById("requestsMessage");
  let selectedOptionId = null;

  function readDraftPayload() {
    const raw = sessionStorage.getItem(STORAGE_SCHEDULER_DRAFT);
    if (!raw) return null;
    try {
      const d = JSON.parse(raw);
      return {
        classrooms: parseCsv(d.classrooms || ""),
        batches: parseCsv(d.batches || ""),
        subjects: parseSubjects(d.subjects || ""),
        faculties: parseFaculties(d.faculties || ""),
        maxClassesPerDay: Number(d.maxClassesPerDay || 5),
        periodsPerDay: Number(d.periodsPerDay || 6),
        days: WEEKDAYS,
        periodStartTime: d.periodStartTime || "09:00",
        periodDurationMinutes: Number(d.periodDurationMinutes || 50),
        intervalBreaks: Array.isArray(d.intervalBreaks) ? d.intervalBreaks : [],
        lunchBreak: d.lunchBreak || { enabled: false, startTime: "", endTime: "" }
      };
    } catch {
      return null;
    }
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderDraftSummary() {
    const raw = sessionStorage.getItem(STORAGE_SCHEDULER_DRAFT);
    if (!raw) {
      draftSummaryEl.innerHTML =
        "<strong>No data saved yet.</strong> Go to <a href='admin-step2.html'>Step 2 — Timetable data</a> first.";
      return;
    }
    try {
      const d = JSON.parse(raw);
      const pStart = d.periodStartTime || "09:00";
      const pDur = d.periodDurationMinutes || "50";
      const intervalText = Array.isArray(d.intervalBreaks) && d.intervalBreaks.length
        ? d.intervalBreaks.map((b, i) => `Interval ${i + 1}: ${b.startTime}-${b.endTime}`).join(", ")
        : "None";
      const lunchText = d.lunchBreak?.enabled
        ? `${d.lunchBreak.startTime || ""}-${d.lunchBreak.endTime || ""}`
        : "None";
      draftSummaryEl.innerHTML = `
        <ul class="summary-list">
          <li><strong>Week:</strong> ${escapeHtml(WEEKDAYS.join(", "))}</li>
          <li><strong>Classrooms:</strong> ${escapeHtml(d.classrooms || "")}</li>
          <li><strong>Batches:</strong> ${escapeHtml(d.batches || "")}</li>
          <li><strong>Subjects:</strong> ${escapeHtml(d.subjects || "")}</li>
          <li><strong>Faculties:</strong> ${escapeHtml(d.faculties || "")}</li>
          <li><strong>Max classes/day:</strong> ${escapeHtml(String(d.maxClassesPerDay))} &nbsp;|&nbsp; <strong>Periods/day:</strong> ${escapeHtml(String(d.periodsPerDay))}</li>
          <li><strong>Period start:</strong> ${escapeHtml(pStart)} &nbsp;|&nbsp; <strong>Period length:</strong> ${escapeHtml(String(pDur))} minutes</li>
          <li><strong>Interval breaks:</strong> ${escapeHtml(intervalText)}</li>
          <li><strong>Lunch break:</strong> ${escapeHtml(lunchText)}</li>
        </ul>`;
    } catch {
      draftSummaryEl.textContent = "Invalid saved data. Re-enter step 2.";
    }
  }

  renderDraftSummary();

  schedulerForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = readDraftPayload();
    if (!payload || !payload.classrooms.length || !payload.batches.length || !payload.subjects.length) {
      setMessage(
        generatorMessage,
        "Missing or invalid data. Complete Step 2 first.",
        "bad"
      );
      return;
    }

    setMessage(generatorMessage, "Generating timetable options…", "");
    setMessage(approveMessage, "", "");
    optionsContainer.innerHTML = "";
    tableWrap.innerHTML = "<p class='subtext'>Generating…</p>";
    approveBtn.disabled = true;
    selectedOptionId = null;

    try {
      const result = await apiPost("/timetable/generate", payload);
      renderOptions(result.options, optionsContainer, tableWrap, (id) => {
        selectedOptionId = id;
        approveBtn.disabled = false;
      });
      setMessage(generatorMessage, `Generated ${result.options.length} option(s).`, "ok");
    } catch (error) {
      setMessage(generatorMessage, error.message, "bad");
      tableWrap.innerHTML = "<p class='subtext'>Failed. Is backend running?</p>";
    }
  });

  approveBtn.addEventListener("click", async () => {
    if (!selectedOptionId) {
      setMessage(approveMessage, "Select an option first.", "bad");
      return;
    }
    try {
      const result = await apiPost("/timetable/approve", { optionId: selectedOptionId });
      setMessage(approveMessage, result.message, "ok");
    } catch (error) {
      setMessage(approveMessage, error.message, "bad");
    }
  });

  async function loadRequests() {
    try {
      setMessage(requestsMessage, "Loading…", "");
      const result = await apiGet("/requests");
      renderRequests(result.requests || [], requestsWrap, async (requestItem) => {
        try {
          const approvedResult = await apiGet("/timetable/approved");
          const approved = approvedResult.approved;
          const meta = approved.meta && approved.meta.days ? approved.meta : null;
          const days = meta?.days || WEEKDAYS;
          const periods = approved.grid?.length || 0;

          const normalizeName = (value) =>
            String(value || "")
              .trim()
              .toLowerCase()
              .replace(/[^a-z0-9]/g, "");

          const reqFacultyRaw = String(requestItem.facultyName || "").trim();
          const reqFacultyNorm = normalizeName(reqFacultyRaw);

          // Collect every faculty seen in approved timetable for fallback selection.
          const facultySet = new Set();

          // Build full class+subject list handled by this faculty from approved timetable.
          const facultySlots = [];
          const seen = new Set();
          for (const row of (approved.grid || [])) {
            if (!Array.isArray(row)) continue;
            for (const cell of row) {
              const slots = Array.isArray(cell) ? cell : (cell && cell !== "-" ? [cell] : []);
              for (const slotText of slots) {
                const parts = String(slotText).split("|").map((p) => p.trim());
                if (parts.length < 4) continue;
                const [batch, subject, room, faculty] = parts;
                facultySet.add(faculty);
                const facultyNorm = normalizeName(faculty);
                const isMatch =
                  facultyNorm === reqFacultyNorm ||
                  facultyNorm.includes(reqFacultyNorm) ||
                  reqFacultyNorm.includes(facultyNorm);
                if (!isMatch) continue;
                const key = `${batch}|${subject}|${room}|${faculty}`;
                if (seen.has(key)) continue;
                seen.add(key);
                facultySlots.push({ batch, subject, room, faculty, slotText: key });
              }
            }
          }

          if (!facultySlots.length) {
            const allFaculties = Array.from(facultySet);
            if (!allFaculties.length) {
              alert("No faculty entries found in approved timetable.");
              return;
            }
            const facultyPickInput = prompt(
              `No direct match for "${reqFacultyRaw}".\nSelect faculty from timetable:\n` +
              allFaculties.map((name, idx) => `${idx + 1}. ${name}`).join("\n"),
              "1"
            );
            if (facultyPickInput == null) return;
            const facultyPickIndex = Number(facultyPickInput) - 1;
            if (
              !Number.isInteger(facultyPickIndex) ||
              facultyPickIndex < 0 ||
              facultyPickIndex >= allFaculties.length
            ) {
              alert("Invalid faculty selection.");
              return;
            }
            const chosenFaculty = allFaculties[facultyPickIndex];

            // Rebuild list for chosen faculty.
            for (const row of (approved.grid || [])) {
              if (!Array.isArray(row)) continue;
              for (const cell of row) {
                const slots = Array.isArray(cell) ? cell : (cell && cell !== "-" ? [cell] : []);
                for (const slotText of slots) {
                  const parts = String(slotText).split("|").map((p) => p.trim());
                  if (parts.length < 4) continue;
                  const [batch, subject, room, faculty] = parts;
                  if (faculty !== chosenFaculty) continue;
                  const key = `${batch}|${subject}|${room}|${faculty}`;
                  if (seen.has(key)) continue;
                  seen.add(key);
                  facultySlots.push({ batch, subject, room, faculty, slotText: key });
                }
              }
            }
            if (!facultySlots.length) {
              alert(`No class/subject entries found for selected faculty: ${chosenFaculty}`);
              return;
            }
          }

          const facultyListText = facultySlots
            .map((item, idx) => `${idx + 1}. ${item.batch} -> ${item.subject} (${item.room})`)
            .join("\n");
          const classPickInput = prompt(
            `Request #${requestItem.id}\nFaculty: ${requestItem.facultyName}\n\n` +
            `Select class+subject to allocate:\n${facultyListText}`,
            "1"
          );
          if (classPickInput == null) return;
          const classPickIndex = Number(classPickInput) - 1;
          if (!Number.isInteger(classPickIndex) || classPickIndex < 0 || classPickIndex >= facultySlots.length) {
            alert("Invalid selection.");
            return;
          }
          const selected = facultySlots[classPickIndex];

          const dayInput = prompt(
            `Request #${requestItem.id}\nEnter day number (1-${days.length})\n` +
            days.map((d, i) => `${i + 1}. ${d}`).join("\n"),
            "1"
          );
          if (dayInput == null) return;
          const dayIndex = Number(dayInput) - 1;
          if (!Number.isInteger(dayIndex) || dayIndex < 0 || dayIndex >= days.length) {
            alert("Invalid day number.");
            return;
          }

          const periodInput = prompt(`Enter period number (1-${periods})`, "1");
          if (periodInput == null) return;
          const periodIndex = Number(periodInput) - 1;
          if (!Number.isInteger(periodIndex) || periodIndex < 0 || periodIndex >= periods) {
            alert("Invalid period number.");
            return;
          }

          const reviewComment = prompt("Optional admin comment", requestItem.requestText || "") || "";
          const reviewedBy = localStorage.getItem("schedulerUsername") || "admin";

          const updateResult = await apiPost("/timetable/edit-approved-slot", {
            requestId: requestItem.id,
            status: "approved",
            reviewedBy,
            comment: reviewComment,
            dayIndex,
            periodIndex,
            // Always append at target cell so admin can allocate selected item quickly.
            slotIndex: 999,
            newSlotText: selected.slotText
          });

          setMessage(requestsMessage, updateResult.message || "Request handled.", "ok");
          renderGrid(updateResult.approved.grid, tableWrap, updateResult.approved.meta || null);
          await loadRequests();
        } catch (error) {
          setMessage(requestsMessage, error.message || "Could not handle request.", "bad");
        }
      });
      setMessage(requestsMessage, `${result.requests?.length || 0} request(s).`, "ok");
    } catch (error) {
      setMessage(requestsMessage, error.message, "bad");
      requestsWrap.innerHTML = "<p class='subtext'>Could not load requests.</p>";
    }
  }

  refreshRequestsBtn?.addEventListener("click", loadRequests);
  loadRequests();

  (async () => {
    try {
      const data = await apiGet("/timetable/options");
      if (Array.isArray(data.options) && data.options.length > 0) {
        renderOptions(data.options, optionsContainer, tableWrap, (id) => {
          selectedOptionId = id;
          approveBtn.disabled = false;
        });
        setMessage(
          generatorMessage,
          data.approvedOptionId
            ? `Loaded saved options. Approved: ${data.approvedOptionId}.`
            : "Loaded saved options. Approve one to publish.",
          "ok"
        );
      }
    } catch {
      /* ok */
    }
  })();
}

function renderOptions(options, container, tableWrap, onSelect) {
  container.innerHTML = "";
  tableWrap.innerHTML = "<p class='subtext'>Select an option to preview.</p>";
  if (!Array.isArray(options) || options.length === 0) {
    tableWrap.innerHTML = "<p class='subtext'>No options returned.</p>";
    return;
  }

  const safeOptions = options.map((option, index) => ({
    id: option.id || `opt-${index + 1}`,
    score: Number(option.score || 0),
    conflicts: Array.isArray(option.conflicts) ? option.conflicts : [],
    grid: Array.isArray(option.grid) ? option.grid : [],
    facultyLoad: option.facultyLoad || {},
    batchLoad: option.batchLoad || {},
    meta: option.meta && option.meta.days ? option.meta : null
  }));

  safeOptions.forEach((option, index) => {
    const card = document.createElement("article");
    card.className = "card";
    const unscheduled = option?.meta?.unscheduledSessions ?? 0;
    card.innerHTML = `
      <h4>Option ${index + 1}</h4>
      <p><strong>Score:</strong> ${option.score}</p>
      <p><strong>Conflicts:</strong> ${option.conflicts.length}</p>
      <p><strong>Unscheduled:</strong> ${unscheduled}</p>
      <p><strong>Faculty:</strong> ${Object.keys(option.facultyLoad).length}</p>
      <p><strong>Batches:</strong> ${Object.keys(option.batchLoad).length}</p>
      <button class="btn option-btn" type="button">Preview</button>
    `;
    card.querySelector(".option-btn").addEventListener("click", () => {
      renderGrid(option.grid, tableWrap, option.meta);
      onSelect(option.id);
      highlightSelectedOption(container, card);
    });
    container.appendChild(card);
  });

  renderGrid(safeOptions[0].grid, tableWrap, safeOptions[0].meta);
  onSelect(safeOptions[0].id);
  const firstCard = container.querySelector(".card");
  if (firstCard) {
    highlightSelectedOption(container, firstCard);
  }
}

function renderGrid(grid, container, meta) {
  if (!Array.isArray(grid) || !grid.length) {
    container.innerHTML = "<p class='subtext'>No timetable data.</p>";
    return;
  }

  const days = meta && meta.days && meta.days.length ? meta.days : WEEKDAYS;
  const periodLabels = meta && meta.periodLabels ? meta.periodLabels : null;
  const colCount = Math.min(days.length, grid[0]?.length || days.length);
  const intervalBreaks = Array.isArray(meta?.intervalBreaks) ? meta.intervalBreaks : [];
  const lunchBreak = meta?.lunchBreak && meta.lunchBreak.enabled ? meta.lunchBreak : null;
  const breaksHtmlParts = [];
  if (intervalBreaks.length) {
    breaksHtmlParts.push(
      `Interval breaks: ${intervalBreaks
        .map((b, i) => `I${i + 1} ${b.startTime}-${b.endTime}`)
        .join(", ")}`
    );
  }
  if (lunchBreak?.startTime && lunchBreak?.endTime) {
    breaksHtmlParts.push(`Lunch break: ${lunchBreak.startTime}-${lunchBreak.endTime}`);
  }

  let html = "";
  if (breaksHtmlParts.length) {
    html += `<p class="subtext"><strong>Break schedule:</strong> ${breaksHtmlParts.join(" | ")}</p>`;
  }
  html += "<table class='tt-table'><thead><tr><th>Period / time</th>";
  for (let d = 0; d < colCount; d += 1) {
    html += `<th>${days[d] || `Day ${d + 1}`}</th>`;
  }
  html += "</tr></thead><tbody>";

  for (let period = 0; period < grid.length; period += 1) {
    const timePart = periodLabels && periodLabels[period] ? periodLabels[period] : "";
    const periodCell = timePart
      ? `<strong>P${period + 1}</strong><br><span class="period-time">${timePart}</span>`
      : `<strong>P${period + 1}</strong>`;
    html += `<tr><td class="period-cell">${periodCell}</td>`;
    for (let day = 0; day < colCount; day += 1) {
      const cell = grid[period][day] ?? "-";
      if (Array.isArray(cell)) {
        if (!cell.length) {
          html += `<td>-</td>`;
        } else {
          const cellHtml = cell
            .map((slot) => {
              const parts = String(slot).split("|").map((p) => p.trim());
              if (parts.length >= 4) {
                return `<strong>${parts[0]}</strong><br>${parts[1]}<br><span class="subtext">${parts[2]} · ${parts[3]}</span>`;
              }
              return String(slot).replaceAll("|", "<br>");
            })
            .join("<div style='height:1px;background:#e5e7eb;margin:2px 0;'></div>");
          html += `<td>${cellHtml}</td>`;
        }
      } else {
        const text = String(cell);
        const parts = text.split("|").map((p) => p.trim());
        if (parts.length >= 4) {
          html += `<td><strong>${parts[0]}</strong><br>${parts[1]}<br><span class="subtext">${parts[2]} · ${parts[3]}</span></td>`;
        } else {
          html += `<td>${text.replaceAll("|", "<br>")}</td>`;
        }
      }
    }
    html += "</tr>";
  }
  html += "</tbody></table>";
  container.innerHTML = html;
}

function highlightSelectedOption(container, activeCard) {
  const cards = container.querySelectorAll(".card");
  cards.forEach((card) => {
    card.style.outline = "";
  });
  activeCard.style.outline = "2px solid #2563eb";
}

async function loadApprovedTimetable(targetWrapId, messageId, options = {}) {
  const { showDraftIfNoApproved = false } = options;
  const tableWrap = document.getElementById(targetWrapId);
  const messageEl = document.getElementById(messageId);
  if (!tableWrap || !messageEl) return;

  const helpHtml = `
    <div class="tt-hint">
      <strong>Why empty?</strong> Admin must complete <strong>Step 3</strong>: Generate → <strong>Approve</strong>.
      Run backend: <code>python backend/server.py</code>
    </div>`;

  try {
    const result = await apiGet("/timetable/approved");
    const meta = result.approved.meta && result.approved.meta.days ? result.approved.meta : null;
    renderGrid(result.approved.grid, tableWrap, meta);
    setMessage(messageEl, `Approved timetable (${result.approved.id})`, "ok");
    return;
  } catch {
    /* continue */
  }

  if (showDraftIfNoApproved) {
    try {
      const opts = await apiGet("/timetable/options");
      const list = opts.options || [];
      const approvedId = opts.approvedOptionId;
      const pick = list.find((o) => o.id === approvedId) || list[0];
      if (pick && Array.isArray(pick.grid) && pick.grid.length) {
        const meta = pick.meta && pick.meta.days ? pick.meta : null;
        renderGrid(pick.grid, tableWrap, meta);
        setMessage(
          messageEl,
          approvedId
            ? `Showing saved option (${pick.id}).`
            : `Draft (${pick.id}) — approval pending.`,
          "bad"
        );
        return;
      }
    } catch {
      /* fall through */
    }
  }

  tableWrap.innerHTML = `${helpHtml}<p class='subtext'>No timetable yet.</p>`;
  setMessage(messageEl, "No approved timetable yet.", "bad");
}

async function loadApprovedTimetableForStudent(targetWrapId, messageId) {
  const tableWrap = document.getElementById(targetWrapId);
  const messageEl = document.getElementById(messageId);
  if (!tableWrap || !messageEl) return;

  const helpHtml = `
    <div class="tt-hint">
      <strong>Why empty?</strong> Admin must complete <strong>Step 3</strong>: Generate → <strong>Approve</strong>.
      Run backend: <code>python backend/server.py</code>
    </div>`;

  const username = localStorage.getItem("schedulerUsername") || "";
  try {
    const result = await apiGet(`/timetable/approved-for-student?username=${encodeURIComponent(username)}`);
    const meta = result.approved.meta && result.approved.meta.days ? result.approved.meta : null;
    renderGrid(result.approved.grid, tableWrap, meta);
    setMessage(messageEl, `Your timetable (${username})`, "ok");
  } catch (error) {
    tableWrap.innerHTML = `${helpHtml}<p class='subtext'>No timetable yet.</p>`;
    const msg = error?.message || "No approved timetable yet.";
    const friendly =
      msg === "Route not found"
        ? "Backend endpoint missing. Stop & restart backend (py backend\\server.py), then hard refresh this page."
        : msg;
    setMessage(messageEl, friendly, "bad");
  }
}

async function loadApprovedTimetableForFaculty(targetWrapId, messageId) {
  const tableWrap = document.getElementById(targetWrapId);
  const messageEl = document.getElementById(messageId);
  if (!tableWrap || !messageEl) return;

  const helpHtml = `
    <div class="tt-hint">
      <strong>Why empty?</strong> Admin must complete <strong>Step 3</strong>: Generate → <strong>Approve</strong>.
      Run backend: <code>python backend/server.py</code>
    </div>`;

  const username = localStorage.getItem("schedulerUsername") || "";
  try {
    const result = await apiGet(`/timetable/approved-for-faculty?username=${encodeURIComponent(username)}`);
    const meta = result.approved.meta && result.approved.meta.days ? result.approved.meta : null;
    renderGrid(result.approved.grid, tableWrap, meta);
    setMessage(messageEl, `Your timetable (${username})`, "ok");
  } catch (error) {
    tableWrap.innerHTML = `${helpHtml}<p class='subtext'>No timetable yet.</p>`;
    const msg = error?.message || "No approved timetable yet.";
    const friendly =
      msg === "Route not found"
        ? "Backend endpoint missing. Stop & restart backend (py backend\\server.py), then hard refresh this page."
        : msg;
    setMessage(messageEl, friendly, "bad");
  }
}

const facultyRequestForm = document.getElementById("facultyRequestForm");
if (facultyRequestForm) {
  requireRole(["faculty"], "faculty-login.html");
  loadApprovedTimetableForFaculty("facultyTableWrap", "facultyTableMessage");
  facultyRequestForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const facultyName = document.getElementById("facultyName").value.trim();
    const requestText = document.getElementById("requestText").value.trim();
    const facultyRequestMessage = document.getElementById("facultyRequestMessage");

    if (!facultyName || !requestText) {
      setMessage(facultyRequestMessage, "Fill all fields.", "bad");
      return;
    }
    try {
      const result = await apiPost("/requests", { facultyName, requestText });
      setMessage(facultyRequestMessage, result.message, "ok");
      facultyRequestForm.reset();
    } catch (error) {
      setMessage(facultyRequestMessage, error.message, "bad");
    }
  });
}

if (document.getElementById("studentTableWrap")) {
  requireRole(["student"], "student-login.html");
  loadApprovedTimetableForStudent("studentTableWrap", "studentTableMessage");
}

function renderRequests(requests, container, onHandlePending) {
  if (!container) return;
  if (!Array.isArray(requests) || requests.length === 0) {
    container.innerHTML = "<p class='subtext'>No requests yet.</p>";
    return;
  }
  let html = "<table class='tt-table'><thead><tr><th>ID</th><th>Faculty</th><th>Request</th><th>Status</th><th>Action</th></tr></thead><tbody>";
  requests.forEach((requestItem) => {
    const isPending = (requestItem.status || "pending") === "pending";
    const actionHtml = isPending
      ? `<button class="btn request-handle-btn" type="button" data-request-id="${requestItem.id}">Handle</button>`
      : `<span class="subtext">Completed</span>`;
    html += `<tr>
      <td>${requestItem.id}</td>
      <td>${requestItem.facultyName}</td>
      <td>${requestItem.requestText}</td>
      <td><span class="pill">${requestItem.status || "pending"}</span></td>
      <td>${actionHtml}</td>
    </tr>`;
  });
  html += "</tbody></table>";
  container.innerHTML = html;
  if (typeof onHandlePending === "function") {
    const buttons = container.querySelectorAll(".request-handle-btn");
    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const requestId = Number(btn.getAttribute("data-request-id"));
        const picked = requests.find((r) => Number(r.id) === requestId);
        if (picked) {
          onHandlePending(picked);
        }
      });
    });
  }
}
