import tempfile
import unittest
from pathlib import Path

from transcride.engine.discovery import discover_models


class ModelLanguageTests(unittest.TestCase):
    def test_whisper_models_advertise_and_default_to_their_tuned_language(self):
        expected = {
            'mlx--whisper-large-v3-lv-late-cv19': ('lv', 'Latvian'),
            'mlx--whisper-large-v3-russian-mlx': ('ru', 'Russian'),
            'mlx--whisper-large-v3-turbo': (None, 'multilingual'),
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in expected:
                (root / name).mkdir()
            models = {model.id: model for model in discover_models(root)}

        for name, (code, language) in expected.items():
            with self.subTest(model=name):
                model = models[name]
                self.assertEqual(model.languages, (code or 'multi',))
                self.assertEqual(model.params['language'], code)
                self.assertEqual(model.tagline, f'Whisper · {language}')
