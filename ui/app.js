const $ = (id) => document.getElementById(id);
const token = () => $("token").value.trim() || sessionStorage.getItem("vanguard-token") || "";
const api = async (path, options = {}) => {
  const headers = { ...(options.body ? { "Content-Type": "application/json" } : {}), ...(options.headers || {}) };
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  const response = await fetch(path, { ...options, headers });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
};
const escapeHtml = (value) => String(value ?? "").replace(/[&<>\"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const time = (value) => value ? new Date(value).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—";
function renderEvent(label, detail, stamp, state = "OK") { return `<div class="event"><span class="event-time">${escapeHtml(time(stamp))}</span><div><strong>${escapeHtml(label)}</strong><p>${escapeHtml(detail)}</p></div><span class="event-status ${state === "TRIP" ? "alert" : state === "WARN" ? "warn" : ""}">${state}</span></div>`; }
function render(data) {
  const killed = Boolean(data.killed);
  const hard = data.hard || data.trips || [];
  const soft = data.soft || [];
  $("protection-state").textContent = killed ? "Protection engaged" : data.ok === false ? "Perimeter requires attention" : "Perimeter clear";
  $("protection-detail").textContent = killed ? "Fathom is held behind the local kill switch." : data.ok === false ? `${hard.length} hard policy event${hard.length === 1 ? "" : "s"} detected.` : "No hard policy trips in the latest signal.";
  $("protection-panel").querySelector(".status-orb").classList.toggle("alert", killed || data.ok === false);
  $("last-signal").textContent = time(data.ts);
  $("signal-age").textContent = data.ts ? "UTC signal received" : "Awaiting signal";
  $("fathom-state").textContent = (data.fathom_pids || []).length ? "ONLINE" : "QUIET";
  $("fathom-pids").textContent = `${(data.fathom_pids || []).length} matching process${(data.fathom_pids || []).length === 1 ? "" : "es"}`;
  $("hard-trips").textContent = hard.length;
  $("soft-signals").textContent = soft.length;
  $("guard-port").textContent = data.config?.guard_port || "8766";
  const events = [...hard.map((x) => renderEvent("Hard policy trip", x.detail, data.ts, "TRIP")), ...soft.map((x) => renderEvent("Soft signal", x.detail, data.ts, "WARN")), ...(data.notes || []).map((x) => renderEvent("Guard note", x.detail, data.ts))];
  $("events").innerHTML = events.length ? events.join("") : renderEvent("Perimeter check complete", "No policy violations detected.", data.ts);
}
async function refresh() { try { const data = await api("/status"); render(data); } catch (error) { $("protection-state").textContent = "Guard unreachable"; $("protection-detail").textContent = error.message; } }
async function action(path, body) { const status = $("form-status"); status.textContent = "Sending command…"; try { const t = token(); if (!t) throw new Error("Enter the guard token first."); sessionStorage.setItem("vanguard-token", t); await api(path, { method: "POST", body: JSON.stringify(body) }); status.textContent = "Command accepted."; await refresh(); } catch (error) { status.textContent = error.message; } }
$("token").value = sessionStorage.getItem("vanguard-token") || "";
$("refresh").addEventListener("click", refresh);
$("check").addEventListener("click", async () => { const status = $("form-status"); status.textContent = "Running read-only check…"; try { const data = await api("/check", { method: "POST", body: JSON.stringify({ auto_kill: false }) }); render(data); status.textContent = "Check complete."; } catch (error) { status.textContent = error.message; } });
$("kill").addEventListener("click", () => action("/kill", { reason: $("reason").value || "operator intervention", stop_fathom: true }));
$("clear").addEventListener("click", () => action("/clear", { restart_fathom: true }));
setInterval(() => { $("clock").textContent = new Date().toLocaleTimeString([], { hour12: false }); }, 1000);
refresh();
