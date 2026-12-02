import unittest

from PIL import Image, ImageDraw, ImageFilter

from piano.floating_piano import FloatingPiano


class GlowTests(unittest.TestCase):
    def test_soft_glow_keeps_its_color_on_transparent_edges(self):
        piano = FloatingPiano.__new__(FloatingPiano)
        piano.Image, piano.Draw, piano.Filter = Image, ImageDraw, ImageFilter
        sprite, _ = piano._glow_sprite(30, False)
        visible = [pixel for pixel in sprite.getdata() if pixel[3] > 5]
        self.assertTrue(visible)
        self.assertGreaterEqual(min(pixel[0] for pixel in visible), 245)
        self.assertGreater(len({pixel[3] for pixel in visible}), 50)


if __name__ == '__main__':
    unittest.main()
