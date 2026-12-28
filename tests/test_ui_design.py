"""Static accessibility and navigation checks, independent of Streamlit."""

from pathlib import Path
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]


def luminance(hex_color):
    rgb = [int(hex_color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    channels = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb]
    return sum(a*b for a, b in zip(channels, (.2126, .7152, .0722)))


def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + .05) / (low + .05)


class UIDesignTests(unittest.TestCase):
    def test_text_and_action_palette_contrast(self):
        theme = tomllib.loads((ROOT / ".streamlit/config.toml").read_text())["theme"]
        for name in ("light", "dark"):
            palette = theme[name]
            with self.subTest(theme=name):
                for background in ("backgroundColor", "secondaryBackgroundColor", "dataframeHeaderBackgroundColor"):
                    self.assertGreaterEqual(contrast(palette["textColor"], palette[background]), 4.5)
                self.assertGreaterEqual(contrast("#FFFFFF", palette["primaryColor"]), 4.5)
                self.assertGreaterEqual(contrast(palette["linkColor"], palette["backgroundColor"]), 4.5)
                self.assertGreaterEqual(contrast(palette["borderColor"], palette["backgroundColor"]), 3.0)

    def test_home_palette_contrast(self):
        for foreground, background in (("#FFF9EE", "#302449"), ("#2A203F", "#F3CD90"),
                                       ("#E6D7F4", "#44335E"), ("#F1E9F9", "#554666")):
            self.assertGreaterEqual(contrast(foreground, background), 4.5)

    def test_local_styles_and_navigation(self):
        styles = (ROOT / "ui/styles.css").read_text()
        self.assertNotIn("https://", styles)
        self.assertIn("@media (max-width: 640px)", styles)
        self.assertNotIn("outline: none", styles)
        source = (ROOT / "app.py").read_text()
        for title in ("Home", "Memories", "Ask", "Evaluation Studio", "Experiments"):
            self.assertIn(f'title="{title}"', source)


if __name__ == "__main__":
    unittest.main()
