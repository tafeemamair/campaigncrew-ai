import io
import unittest
import zipfile
from xml.etree import ElementTree as ET
from backend.campaign_service import CampaignService
from backend.models import Brief
from backend.rendering import SVGRenderer


class SVGRenderingTests(unittest.TestCase):
    def test_approved_svg_export(self):
        service = CampaignService()
        result = service.create(Brief('Brand <creative>','Product','Goal','Audience','Tone',('#123456','#abcdef'),('Instagram',),3))
        cid=result['campaign_id']
        with self.assertRaises(ValueError): service.export(cid,SVGRenderer())
        service.review(cid,True)
        with zipfile.ZipFile(io.BytesIO(service.export(cid,SVGRenderer()))) as archive:
            self.assertEqual(set(archive.namelist()),{'creative.svg','campaign.json','calendar.csv'})
            root=ET.fromstring(archive.read('creative.svg'))
            self.assertEqual(root.attrib['width'],'1080')
            self.assertEqual(root.attrib['height'],'1080')
            self.assertIn('Brand <creative>', ''.join(root.itertext()))
            self.assertFalse(any(element.tag.endswith('script') for element in root.iter()))
