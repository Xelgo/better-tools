"""Standard platform pictures in the form preview: a placeholder with the name instead of a guess."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_reader  # noqa: F401 - adds the reader and the shared checks to the path
from check_forms import expect, project, reader, sync_playwright


def control(kind, name, number, picture, extra=""):
    return (f'<{kind} name="{name}" id="{number}">{extra}<Picture><Ref>StdPicture.{picture}</Ref></Picture>'
            f'</{kind}>')


class StandardPictures(unittest.TestCase):
    def test_placeholder(self):
        button = "<Representation>Picture</Representation>"
        command = "<CommandName>Form.StandardCommand.Refresh</CommandName>"
        controls = (control("PictureDecoration", "Декорация", 30, "NoSuchPicture")
                    + control("PictureDecoration", "Узкая", 31, "AnotherUnknownPicture", "<Width>3</Width>")
                    + control("PictureDecoration", "Знакомая", 32, "Print")
                    + control("Button", "Кнопка", 33, "NoSuchPicture", button + command))
        with TemporaryDirectory() as temp, patch.dict(os.environ, ONEC_NO_LSP="1"):
            root = Path(temp).resolve() / "Проект"
            data = project(root, controls)
            with reader(root) as url, sync_playwright() as pw:
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1570, "height": 940})
                    page.set_default_timeout(8000)
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    page.goto(url)
                    page.locator("#tabs .tab").filter(has_text=data["form"]).click()
                    boxes = page.locator("#preview .picture")
                    expect(boxes).to_have_count(3)
                    expect(boxes.nth(0).locator(".unknownPicture svg")).to_be_visible()
                    expect(boxes.nth(0).locator(".pictureName")).to_have_text("NoSuchPicture")
                    # A narrow picture keeps its width, the full name stays in the tooltip.
                    self.assertLessEqual(boxes.nth(1).bounding_box()["width"], 40)
                    expect(boxes.nth(1).locator(".glyph")).to_have_attribute("title", "AnotherUnknownPicture")
                    # A picture that the preview draws itself has the name only in the tooltip.
                    expect(boxes.nth(2).locator(".glyph")).to_have_attribute("title", "Print")
                    expect(boxes.nth(2).locator(".unknownPicture, .pictureName")).to_have_count(0)
                    # The icon of the command would pass for the picture chosen by the developer.
                    glyph = page.locator("#preview .cmd .unknownPicture")
                    expect(glyph).to_have_count(1)
                    expect(glyph).to_have_attribute("title", "NoSuchPicture")
                    expect(page.locator("#preview .cmd .pictureName")).to_have_count(0)
                    self.assertEqual(errors, [])
                finally:
                    browser.close()


if __name__ == "__main__":
    unittest.main()
