import { availableParallelism } from "node:os";
import { configDefaults, defineConfig } from "vitest/config";

const WINDOWS_MAX_WORKERS = 4;

export default defineConfig({
  plugins: [
    {
      name: "windows-vitest-worker-limit",
      configureVitest({ project, vitest }) {
        if (process.platform !== "win32" || vitest.mode !== "test") return;
        // Vitest has already resolved explicit and serial worker limits.
        if (project.config.maxWorkers !== undefined || vitest.config.maxWorkers !== undefined) return;

        const cpus = availableParallelism();
        const automaticWorkers = Math.max(1, vitest.config.watch ? Math.floor(cpus / 2) : cpus - 1);
        if (automaticWorkers > WINDOWS_MAX_WORKERS) {
          project.config.maxWorkers = WINDOWS_MAX_WORKERS;
        }
      },
    },
  ],
  test: {
    exclude: [...configDefaults.exclude, "**/.artifacts/**", "research/**", "**/dist/**"],
  },
});
