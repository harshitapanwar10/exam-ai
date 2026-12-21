"""Lock every Django-owned table away from Supabase's public REST API (PostgREST).

Django connects as the database owner and enforces permissions in the API layer. Supabase,
however, also exposes the `public` schema over HTTP to the `anon`/`authenticated` roles.
Enabling Row Level Security with NO policies (and revoking grants) makes those tables
unreachable that way, while Django (owner role) keeps full access.

Run after every `migrate`:   python manage.py enable_rls
"""
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Enable RLS (deny-all for anon/authenticated) on all tables in the public schema."

    def handle(self, *args, **opts):
        if connection.vendor != "postgresql":
            self.stderr.write("Not PostgreSQL; nothing to do.")
            return
        with connection.cursor() as c:
            c.execute("select rolname from pg_roles where rolname in ('anon','authenticated')")
            api_roles = [r[0] for r in c.fetchall()]
            c.execute("select tablename from pg_tables where schemaname='public'")
            tables = [r[0] for r in c.fetchall()]
            for t in tables:
                c.execute(f'ALTER TABLE public."{t}" ENABLE ROW LEVEL SECURITY')
                for role in api_roles:
                    c.execute(f'REVOKE ALL ON public."{t}" FROM {role}')
            for role in api_roles:
                c.execute(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {role}")
        self.stdout.write(self.style.SUCCESS(f"RLS enabled and API-role grants revoked on {len(tables)} tables."))
