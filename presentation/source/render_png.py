import asyncio, sys
sys.path.insert(0, '/home/daslaptop/OCR/scout')
import scout  # noqa: sets LD_LIBRARY_PATH for Chromium
from playwright.async_api import async_playwright
async def main(html, png):
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1920, "height": 1080})
        await pg.goto("file://" + html); await pg.wait_for_timeout(500)
        await pg.screenshot(path=png, clip={"x": 0, "y": 0, "width": 1920, "height": 1080})
        await b.close()
asyncio.run(main(sys.argv[1], sys.argv[2]))
