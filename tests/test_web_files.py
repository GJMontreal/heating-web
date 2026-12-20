import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
FILES = sorted(path for path in WEB.iterdir() if path.suffix in {".html", ".js", ".css"})
MARKUP_SINKS = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function")


def test_the_web_folder_has_pages_to_check():
  assert {path.name for path in FILES} >= {"index.html", "style.css", "main.js"}


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_no_file_reaches_outside_the_device(path):
  text = path.read_text().replace("http://www.w3.org/2000/svg", "")

  assert not re.search(r"https?://|//cdn\.|@import", text)


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_no_file_writes_markup_from_data(path):
  text = path.read_text()

  assert not [sink for sink in MARKUP_SINKS if sink in text]


@pytest.mark.parametrize("path", FILES, ids=lambda path: path.name)
def test_only_the_api_client_names_a_request_method(path):
  methods = re.findall(r"request\(\s*\"(\w+)\"", path.read_text())

  assert set(methods) <= ({"GET", "PUT"} if path.name == "api.js" else set())


def test_the_alarm_page_does_not_call_fetch_itself():
  assert "fetch(" not in (WEB / "alarms.js").read_text()


def test_the_page_names_itself_from_the_site_route_with_text_content():
  script = (WEB / "site.js").read_text()

  assert "/api/site" in script
  assert "document.title = name" in script
  assert "heading.textContent = name" in script


def test_the_boost_page_does_not_call_fetch_itself():
  assert "fetch(" not in (WEB / "boost.js").read_text()


def test_the_boost_page_is_in_the_nav_and_has_a_section():
  page = (WEB / "index.html").read_text()

  assert 'href="#boost"' in page
  assert 'id="view-boost"' in page


def test_the_boost_page_sends_the_default_and_the_zones_in_one_payload():
  script = (WEB / "boost.js").read_text()

  assert "payload(defaultRow.input.value, entries)" in script
  assert 'put("/api/boost"' in script
