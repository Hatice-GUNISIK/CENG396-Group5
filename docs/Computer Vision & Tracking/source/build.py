"""Print the Module 3 documents from these HTML sources to PDF with a headless Chromium browser.

    python build.py                   the current documents, written one folder up
    python build.py NAME [NAME ...]   only these (HTML file names without .html)

Works on macOS and Windows (and Linux): it looks for Google Chrome, then Microsoft Edge, then Chromium.
Set CHROME to a browser's full path to use another one. No LaTeX or other tools are needed.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent

# The documents this folder currently builds. The revision 2 sources are kept as they were sent; build
# them only on purpose (python build.py Strata_Module3_Documentation), the result depends on the fonts.
DOCUMENTS = ["Strata_Module3_Documentation_Rev3", "Module3_Progress_Report_Rev3"]


def browser_candidates(platform=sys.platform, env=os.environ):
    """Possible browser executables, most wanted first."""
    if env.get("CHROME"):
        yield Path(env["CHROME"])
    if platform == "darwin":
        for app, exe in [("Google Chrome", "Google Chrome"), ("Microsoft Edge", "Microsoft Edge"),
                         ("Chromium", "Chromium")]:
            yield Path("/Applications") / f"{app}.app" / "Contents" / "MacOS" / exe
    elif platform.startswith("win"):
        bases = [env.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        for rel in [("Google", "Chrome", "Application", "chrome.exe"),
                    ("Microsoft", "Edge", "Application", "msedge.exe")]:
            for base in bases:
                if base:
                    yield Path(base).joinpath(*rel)
    else:
        for name in ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"]:
            found = shutil.which(name)
            if found:
                yield Path(found)


def find_browser(platform=sys.platform, env=os.environ):
    for p in browser_candidates(platform, env):
        if p.is_file():
            return p
    return None


def print_command(browser, html, pdf, profile=None):
    cmd = [str(browser), "--headless", "--disable-gpu", "--no-pdf-header-footer",
           "--allow-file-access-from-files", "--no-first-run", "--no-default-browser-check"]
    if profile:
        cmd.append(f"--user-data-dir={profile}")
    return cmd + [f"--print-to-pdf={pdf}", Path(html).resolve().as_uri()]


def build(name, browser, out_dir=OUT):
    html = HERE / f"{name}.html"
    if not html.is_file():
        raise FileNotFoundError(f"{html} not found")
    pdf = Path(out_dir) / f"{name}.pdf"
    before = pdf.stat().st_mtime_ns if pdf.exists() else None
    # A profile of its own, so a browser window that is already open does not take over the job.
    with tempfile.TemporaryDirectory(prefix="m3-docs-") as profile:
        run = subprocess.run(print_command(browser, html, pdf, profile), capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=180)
    if not pdf.exists() or pdf.stat().st_mtime_ns == before or pdf.stat().st_size == 0:
        raise RuntimeError(f"the browser did not write {pdf} (exit {run.returncode}):\n{run.stderr[-2000:]}")
    return pdf


def main(argv=None):
    names = (sys.argv[1:] if argv is None else argv) or DOCUMENTS
    browser = find_browser()
    if browser is None:
        print("No Chrome, Edge or Chromium found. Install one, or set CHROME to its full path.", file=sys.stderr)
        return 1
    print(f"Using {browser}")
    for name in names:
        print(f"wrote {build(name, browser)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
