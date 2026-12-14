"""Preview the public Pages output with uvicorn app:app --host 0.0.0.0 --port 8888."""
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route

SITE = Path(__file__).resolve().parent / "site"
REPORTS = {
    "index.html", "announcements.html", "details.html", "insights.html",
    "hkex_buyback_20260404_20260411.html", "hkex_buyback_detail_20260301_20260331.html",
}


async def health(request):
    complete = all((SITE / name).is_file() for name in REPORTS)
    return JSONResponse({"status": "ok" if complete else "missing", "reports": complete},
                        status_code=200 if complete else 503)


async def report(request):
    name = request.path_params.get("name", "index.html")
    path = SITE / name
    if name not in REPORTS or path.is_symlink():
        return PlainTextResponse("Not found", status_code=404)
    if not path.is_file():
        return PlainTextResponse("本地报告尚未生成，请在项目根目录运行 python3 build_site.py。", status_code=503)
    return FileResponse(path, headers={"Cache-Control": "no-store"})


routes = [Route("/", report), Route("/api/health", health), Route("/{name}", report)]
app = Starlette(routes=[*routes, Mount("/hkex-buyback-monitor-lixinger", routes=routes)])
