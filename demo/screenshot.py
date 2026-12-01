"""Builds the demo Gantt chart and saves the README screenshot as example-gantt.png.

The script needs Playwright with Chromium: pip install playwright && playwright install chromium
"""

import os
import subprocess
import sys

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
CHART = os.path.join(HERE, "plannings", "gantt.html")
SCREENSHOT = os.path.join(os.path.dirname(HERE), "example-gantt.png")

subprocess.run([sys.executable, os.path.join(HERE, "demo.py")], check=True)

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(viewport={"width": 1800, "height": 1008})
    # The Today button and the plan comparison use the browser clock, so set it to the moment of the demo plan
    page.clock.set_fixed_time("2026-11-13T10:00:00")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("file://" + CHART)
    page.wait_for_timeout(2500)
    page.click("#toolbar button:text-is('Month')")
    page.wait_for_timeout(300)
    page.evaluate("gantt.scrollTo(gantt.posFromDate(new Date(2026, 9, 26)), null)")
    with open(os.path.join(HERE, "rosette.svg"), encoding="utf-8") as f:
        page.evaluate("""svg => {
            var rosette = document.createElement("div");
            rosette.innerHTML = svg;
            rosette.style.cssText = "position: fixed; top: 4px; right: 28px; z-index: 10000; pointer-events: none;" +
                "filter: drop-shadow(2px 4px 4px rgba(0, 0, 0, 0.35)); transform: rotate(8deg);";
            document.body.appendChild(rosette);
        }""", f.read())
    page.wait_for_timeout(400)
    page.screenshot(path=SCREENSHOT)
    browser.close()

if errors:
    sys.exit("The chart has errors: " + "; ".join(errors))
print(f"Saved {SCREENSHOT}")
