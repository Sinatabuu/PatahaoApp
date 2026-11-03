from io import StringIO
import socket
from types import SimpleNamespace
from unittest.mock import patch
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

MODULE = 'core.management.commands.scan_operations'


class ScanCommandTests(SimpleTestCase):
    def run_command(self, results, vendor='postgresql'):
        output = StringIO()
        db = SimpleNamespace(vendor=vendor, settings_dict={'HOST': 'postgres.railway.internal', 'PORT': '5432'})
        with patch(MODULE+'.connection', db), patch(MODULE+'.socket.getaddrinfo', side_effect=results) as dns, patch(MODULE+'.time.sleep') as sleep, patch(MODULE+'.scan_operations', return_value=7) as scan:
            call_command('scan_operations', stdout=output)
        return output.getvalue(), dns, sleep, scan

    def test_ready_dns_scans_once_without_waiting(self):
        output, dns, sleep, scan = self.run_command([[(socket.AF_INET,)]])
        self.assertIn('Operations scan completed: 7 current issues.', output)
        self.assertEqual(dns.call_count, 1)
        sleep.assert_not_called(); scan.assert_called_once_with()

    def test_startup_dns_recovers_before_any_scan(self):
        output, dns, sleep, scan = self.run_command([socket.gaierror(), socket.gaierror(), [(socket.AF_INET6,)]])
        self.assertEqual(dns.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2, 4])
        scan.assert_called_once_with()
        self.assertIn('retry 2/5', output)
        self.assertIn('Operations scan completed:', output)

    def test_persistent_dns_failure_never_scans_or_claims_success(self):
        output=StringIO()
        db=SimpleNamespace(vendor='postgresql', settings_dict={'HOST':'private-host','PORT':'5432'})
        with patch(MODULE+'.connection',db), patch(MODULE+'.socket.getaddrinfo',side_effect=socket.gaierror('sensitive driver context')), patch(MODULE+'.time.sleep') as sleep, patch(MODULE+'.scan_operations') as scan:
            with self.assertRaises(CommandError) as exc:
                call_command('scan_operations',stdout=output)
        scan.assert_not_called()
        self.assertEqual(sleep.call_count,5)
        self.assertEqual(sum(c.args[0] for c in sleep.call_args_list),30)
        self.assertNotIn('sensitive',str(exc.exception))
        self.assertNotIn('Operations scan completed:',output.getvalue())

    def test_sqlite_skips_private_dns_preflight(self):
        _, dns, sleep, scan=self.run_command([],vendor='sqlite')
        dns.assert_not_called();sleep.assert_not_called();scan.assert_called_once_with()

    def test_scan_failure_is_not_retried_or_reported_as_success(self):
        output=StringIO()
        db=SimpleNamespace(vendor='postgresql',settings_dict={'HOST':'host','PORT':'5432'})
        with patch(MODULE+'.connection',db),patch(MODULE+'.socket.getaddrinfo',return_value=[(socket.AF_INET,)]),patch(MODULE+'.scan_operations',side_effect=RuntimeError('scan failed')) as scan:
            with self.assertRaises(RuntimeError):call_command('scan_operations',stdout=output)
        scan.assert_called_once_with()
        self.assertNotIn('Operations scan completed:',output.getvalue())
