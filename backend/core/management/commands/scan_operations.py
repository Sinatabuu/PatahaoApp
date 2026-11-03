import socket
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from core.operations import scan_operations


class Command(BaseCommand):
    help = 'Refresh the staff operations queue on the configured schedule; does not send messages or alter business records.'

    def wait_for_database_dns(self):
        # A short-lived scheduled container can start before private DNS is ready.
        # This checks DNS only. Never replay a scan or a financial operation.
        if connection.vendor != 'postgresql':
            return
        host = connection.settings_dict.get('HOST', '')
        if not host or host.startswith('/'):
            return
        port = connection.settings_dict.get('PORT') or 5432
        delays = (2, 4, 8, 8, 8)
        for attempt in range(len(delays) + 1):
            try:
                socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
                return
            except socket.gaierror:
                if attempt == len(delays):
                    raise CommandError(
                        'Database DNS is still unavailable after six checks. '
                        'No scan was started. Verify the scanner and database are '
                        'in the same Railway project and environment, and check '
                        'Railway private networking. Database credentials were not logged.'
                    ) from None
                delay = delays[attempt]
                self.stdout.write(
                    f'Database DNS unavailable; retry {attempt + 1}/5 in {delay}s.'
                )
                self.stdout.flush()
                time.sleep(delay)

    def handle(self, *args, **options):
        self.wait_for_database_dns()
        count = scan_operations()
        self.stdout.write(self.style.SUCCESS(f'Operations scan completed: {count} current issues.'))
