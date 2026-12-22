"""Black-box check of a Streamlit session and the independently served static build."""

import argparse
import csv
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from app import load_package, summary


def inspect_page(browser, url, archive, full):
    errors = []
    ctx = browser.new_context(viewport={"width": 1380, "height": 990}, locale="en-US")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url, wait_until="domcontentloaded")
    loc = page.locator
    loc("#total:not(:empty)").wait_for(timeout=30000)
    assert loc("#day option").count() == len(archive.days) == 61
    assert loc("#curve path").count() > 4
    index = loc("#day").input_value()
    check = [0, 2, 4, 12, 54, 60] if not full else list(range(61))
    print("Inspecting", url, flush=True)
    for i in check:
        date = list(archive.days)[i]
        rows = archive.days[date].intervals
        loc("#day").select_option(str(i))
        assert loc("#prev").is_disabled() == (i == 0) and loc("#next").is_disabled() == (i == 60)
        expected = summary(rows, archive.manifest["threshold_kwh"])
        assert loc("#total").inner_text() == f"{expected.total_kwh:,.2f}"
        h = expected.peak_hours[0]
        assert loc("#peak").inner_text() == f"{h:02d}:00–{h + 1:02d}:00"
        assert loc("#count").inner_text() == str(len(expected.above))
        assert loc(".alertPoint").count() == len(expected.above)
        assert loc("#readings tr.hot td:first-child").all_text_contents() == list(expected.above)
        actual = loc("#readings td:nth-child(2)").all_text_contents()
        assert len(actual) == 96 and all(
            math.isclose(float(x), y, abs_tol=1e-7) for x, y in zip(actual, rows.forecast_kwh)
        )
        assert loc("#readings td:nth-child(3)").all_text_contents() == [
            f"{x:,.2f}" for x in rows.actual_kwh
        ]
    loc("#day").select_option(index)
    loc("#prev").click()
    loc("#next").click()
    assert loc("#day").input_value() == index
    loc("#curve").hover()
    assert "Forecast" in loc("#tip").inner_text()
    loc("#weekly").check()
    loc("#observed").uncheck()
    assert loc("#actualInfo").is_hidden()
    assert "Last week" in loc("#columns").inner_text()
    values = loc("#readings td:nth-child(2)").all_text_contents()
    loc("#limit").fill("65")
    loc("#limit").press("Tab")
    assert loc("#readings td:nth-child(2)").all_text_contents() == values
    rows = list(archive.days.values())[int(index)].intervals
    flags = summary(rows, 65).above
    loc("#jump").click()
    assert loc("#readings td:first-child").all_text_contents() == list(flags)
    with TemporaryDirectory() as t:
        with page.expect_download() as download:
            loc("#save").click()
        path = Path(t) / "values.csv"
        download.value.save_as(path)
        with path.open(encoding="utf8", newline="") as f:
            data = list(csv.DictReader(f))
        assert len(data) == 96 and data[-1]["end"] == "24:00"
        assert [float(r["forecast_kwh"]) for r in data] == rows.forecast_kwh.tolist()
        assert [r["above_threshold"] == "true" for r in data] == (rows.forecast_kwh > 65).tolist()
    loc("#limit").fill("200")
    loc("#limit").press("Tab")
    assert "No forecasts" in loc("#readings").inner_text()
    # Another session must start with a clean threshold, date, and switches.
    other = browser.new_page()
    other.goto(url, wait_until="domcontentloaded")
    other.locator("#total:not(:empty)").wait_for(timeout=30000)
    assert float(other.locator("#limit").input_value()) == archive.manifest["threshold_kwh"]
    assert other.locator("#observed").is_checked() and not other.locator("#weekly").is_checked()
    assert loc("#limit").input_value() == "200"
    other.close()
    loc("#reset").click()
    assert float(loc("#limit").input_value()) == archive.manifest["threshold_kwh"]
    loc("#level").press("Home")
    assert loc("#limit").input_value() == "0"
    loc("#reset").click()
    loc("#all").click()
    page.set_viewport_size({"width": 375, "height": 810})
    loc("#observed").check()
    loc("#day").select_option("60")
    assert (
        loc("#total").inner_text()
        == f"{summary(list(archive.days.values())[-1].intervals, 65).total_kwh:,.2f}"
    )
    assert loc("#steel").evaluate("el=>el.scrollWidth<=el.clientWidth")
    assert not errors, errors
    ctx.close()
    print(
        f"Verified {len(check)} days, controls, CSV, two independent sessions and mobile layout.",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--channel", default="chrome")
    args = parser.parse_args()
    archive = load_package(Path("demo"))
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel, headless=True)
        for url in args.urls:
            inspect_page(browser, url, archive, args.full)
        browser.close()
