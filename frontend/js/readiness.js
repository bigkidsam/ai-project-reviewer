// Engineering & Stack Readiness Matcher (Jobscan-style project-to-role fit)

export const READINESS_PROFILES = {
  backend: {
    label: "Production Backend",
    requirements: ["api", "tests", "docker", "readme", "security", "ci", "config"],
  },
  fullstack_ai: {
    label: "Full-Stack + AI App",
    requirements: ["backend", "frontend", "ai", "tests", "docker", "readme", "security"],
  },
  ml_pipeline: {
    label: "ML / Data Pipeline",
    requirements: ["python", "ml", "tests", "readme", "docs", "requirements"],
  },
  custom: {
    label: "Custom Checklist",
    requirements: ["fastapi", "docker", "pytest", "readme", "ci"],
  },
};

const SIGNAL_RULES = {
  tests: (ctx) => ctx.meta.has_tests || ctx.meta.test_file_count > 0 || ctx.paths.some((p) => p.includes("test")),
  pytest: (ctx) => ctx.meta.has_tests || ctx.paths.some((p) => p.includes("test") || p.includes("pytest")),
  docker: (ctx) => ctx.paths.some((p) => p.includes("dockerfile") || p.includes("docker-compose")),
  ci: (ctx) => ctx.paths.some((p) => p.includes(".github/workflows") || p.includes(".gitlab-ci")),
  readme: (ctx) => Boolean(ctx.meta.has_readme) || ctx.paths.some((p) => p.endsWith("readme.md")),
  docs: (ctx) => Boolean(ctx.meta.has_docs) || ctx.paths.some((p) => p.includes("docs/")),
  backend: (ctx) => Boolean(ctx.meta.has_backend) || (ctx.meta.python_files || 0) > 0,
  frontend: (ctx) => Boolean(ctx.meta.has_frontend) || (ctx.meta.frontend_file_count || 0) > 0,
  ai: (ctx) => Boolean(ctx.meta.has_ai_code) || ctx.paths.some((p) => p.includes("llm") || p.includes("ai")),
  ml: (ctx) => Boolean(ctx.meta.has_ml_code) || ctx.paths.some((p) => p.includes("model") || p.includes("train")),
  security: (ctx) => ((ctx.metrics.severity_counts || {}).critical || 0) === 0,
  api: (ctx) => ctx.paths.some((p) => p.includes("api") || p.includes("route") || p.includes("main.py")),
  config: (ctx) => ctx.paths.some((p) => p.includes("config") || p.includes(".env")),
  python: (ctx) => (ctx.meta.python_files || 0) > 0 || ctx.paths.some((p) => p.endsWith(".py")),
  requirements: (ctx) => ctx.paths.some((p) => p.includes("requirements") || p.includes("pyproject") || p.includes("package.json")),
};

export function evaluateReadiness(reviewData, requirementList) {
  const meta = reviewData?.repository_metadata || {};
  const metrics = reviewData?.metrics || {};
  const paths = (reviewData?.analyzed_files || []).map((f) => String(f).toLowerCase());
  const ctx = { meta, metrics, paths };

  const cleanReqs = requirementList
    .map((r) => r.trim().toLowerCase())
    .filter(Boolean);

  const matched = [];
  const missing = [];

  for (const req of cleanReqs) {
    const rule = SIGNAL_RULES[req];
    const isMatch = rule ? rule(ctx) : paths.some((p) => p.includes(req));
    if (isMatch) matched.push(req);
    else missing.push(req);
  }

  const total = cleanReqs.length;
  const percent = total > 0 ? Math.round((matched.length / total) * 100) : 0;
  return { percent, matched, missing, total };
}
