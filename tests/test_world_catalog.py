from unittest import TestCase

from tools.world_catalog import _ingest_region_payload


class WorldCatalogFormatTests(TestCase):
    def test_region_dict_and_legacy_list_are_equivalent(self):
        content = {"locations": {"Example Chest": {"ID": 6001, "vanilla item": "Health"}},
                   "events": {"Boss defeated": {"item": "Victory"}}}
        modern, legacy = {}, {}
        for payload, seen in [({"Example Region": content}, modern),
                              ([{"name": "Example Region", **content}], legacy)]:
            _ingest_region_payload(payload, area="Example", in_ap=True, seen=seen, overwrite=True)
        self.assertEqual(modern, legacy)
        self.assertEqual(modern["Example Chest"].ap_id, 6001)
        self.assertEqual(modern["Example Chest"].kind, "chest")
        self.assertEqual(modern["Boss defeated"].kind, "goal")

    def test_local_overlay_remains_deferred(self):
        seen = {}
        _ingest_region_payload([{"name": "Hotel", "locations": {"Hotel Chest": {"ID": 2000}}}],
                               area="Hotel", in_ap=False, seen=seen, overwrite=True)
        self.assertFalse(seen["Hotel Chest"].in_ap)
