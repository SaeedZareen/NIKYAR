// سرور تولید برای تست دود: پایگاه داده‌ی تازه در پوشه‌ی موقت، سپس backend/serve.py
// که بیلد ساخته‌شده‌ی فرانت‌اند (frontend/dist) و API را با CSP واقعی تولید سرو می‌کند.
// برخلاف e2e معمول (Vite dev بدون CSP)، این همان نمونه‌ای است که مشتری نصب می‌کند.
import { spawn, spawnSync } from "node:child_process"
import { rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"

const backend = path.resolve(import.meta.dirname, "../../backend")
const python = path.resolve(backend, "..", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python")
const dataDir = path.join(tmpdir(), "nikyar-e2e-production")
const port = process.env.E2E_PRODUCTION_PORT ?? "8200"
const env = {
  ...process.env,
  NIKYAR_DATA_DIR: dataDir,
  NIKYAR_WORKER_INTERVAL: "1",
  NIKYAR_FAKE_DELIVERY: path.join(dataDir, "outbox"),
}

rmSync(dataDir, { recursive: true, force: true })
const limits = `from core.settings.models import SettingsValue; SettingsValue.objects.create(section="system", values={"login_rate": 1000, "submit_rate": 1000})`
for (const args of [["migrate", "-v", "0"], ["shell", "-c", limits]]) {
  const r = spawnSync(python, ["manage.py", ...args], { cwd: backend, env, stdio: "inherit" })
  if (r.status !== 0) process.exit(r.status ?? 1)
}
const server = spawn(python, ["serve.py", "--port", port], { cwd: backend, env, stdio: "inherit" })
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.kill(signal))
server.on("exit", (code) => process.exit(code ?? 0))
