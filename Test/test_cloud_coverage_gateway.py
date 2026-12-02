import ssl
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import certifi

from Technical.cloud_coverage_gateway import CloudCoverageGateway


class CloudCoverageGatewayTest(unittest.TestCase):
    @patch("Technical.cloud_coverage_gateway.urlopen")
    def test_request_verifies_tls_with_certifi(self, urlopen):
        with patch("Technical.cloud_coverage_gateway.ssl.create_default_context",
                   wraps=ssl.create_default_context) as create_context:
            gateway = CloudCoverageGateway(41.8781, -87.6298)
            urlopen.return_value = BytesIO(b'{"current":{"cloud_cover":4}}')
            self.assertEqual(gateway.get_cloud_coverage(), 4.0)
        create_context.assert_called_once_with(cafile=certifi.where())
        context = urlopen.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)

    @patch("Technical.cloud_coverage_gateway.monotonic")
    @patch("Technical.cloud_coverage_gateway.urlopen")
    def test_fetches_chicago_cloud_cover_and_refreshes_after_15_minutes(self, urlopen, clock):
        gateway = CloudCoverageGateway(41.8781, -87.6298)
        urlopen.side_effect = [
            BytesIO(b'{"current":{"cloud_cover":0}}'),
            BytesIO(b'{"current":{"cloud_cover":100}}'),
        ]
        clock.return_value = 100
        self.assertEqual(gateway.get_cloud_coverage(), 0.0)
        url = urlsplit(urlopen.call_args.args[0])
        self.assertEqual(url.hostname, "api.open-meteo.com")
        self.assertEqual(url.path, "/v1/forecast")
        self.assertEqual(parse_qs(url.query), {
            "latitude": ["41.8781"], "longitude": ["-87.6298"], "current": ["cloud_cover"],
        })
        clock.return_value = 999
        self.assertEqual(gateway.get_cloud_coverage(), 0.0)
        urlopen.assert_called_once()
        clock.return_value = 1000
        self.assertEqual(gateway.get_cloud_coverage(), 100.0)

    @patch("Technical.cloud_coverage_gateway.monotonic")
    @patch("Technical.cloud_coverage_gateway.urlopen")
    def test_timeout_yields_missing_reading_then_recovers(self, urlopen, clock):
        gateway = CloudCoverageGateway(41.8781, -87.6298)
        urlopen.side_effect = [TimeoutError(), BytesIO(b'{"current":{"cloud_cover":78.5}}')]
        clock.return_value = 100
        with self.assertLogs(CloudCoverageGateway.__module__, level="WARNING"):
            self.assertIsNone(gateway.get_cloud_coverage())
        clock.return_value = 159
        self.assertIsNone(gateway.get_cloud_coverage())
        clock.return_value = 160
        self.assertEqual(gateway.get_cloud_coverage(), 78.5)

    @patch("Technical.cloud_coverage_gateway.urlopen")
    def test_invalid_responses_yield_missing_readings(self, urlopen):
        for payload in (b"invalid", b"{}", b'{"current":{"cloud_cover":true}}',
                        b'{"current":{"cloud_cover":null}}', b'{"current":{"cloud_cover":101}}'):
            with self.subTest(payload=payload), self.assertLogs(CloudCoverageGateway.__module__):
                urlopen.return_value = BytesIO(payload)
                self.assertIsNone(CloudCoverageGateway(41.8781, -87.6298).get_cloud_coverage())
