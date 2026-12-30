import unittest

from auctionhouse.presentation import item_quality, quality_class


class QualityPresentationTests(unittest.TestCase):
    def test_localized_quality_classes(self):
        for label, expected in (
            ("Schlecht", "poor"), ("Verbreitet", "common"),
            ("Ungewöhnlich", "uncommon"), ("Selten", "rare"),
            ("Episch", "epic"), ("Legendär", "legendary"),
            ("Artefakt", "artifact"), ("Erbstück", "heirloom"),
            (" Rare ", "rare"), ("UNCOMMON", "uncommon"),
            ("Legendary", "legendary"), (None, "unknown"),
            ("other", "unknown"), ("<script>", "unknown"),
        ):
            with self.subTest(label=label):
                self.assertEqual(quality_class(label), "quality-" + expected)

    def test_known_preview_then_catalog_without_invented_quality(self):
        self.assertEqual(item_quality({"tooltip": {"quality": "Episch"}, "quality": "Rare"}), "Episch")
        self.assertEqual(item_quality({"tooltip": {"quality": "Unbekannt"}, "quality": "Rare"}), "Rare")
        self.assertIsNone(item_quality({"tooltip": {"quality": "Unbekannt"}}))
        self.assertIsNone(item_quality({}))
