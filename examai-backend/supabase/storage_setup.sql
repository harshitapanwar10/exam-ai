-- Run once in the Supabase SQL editor.
-- The bucket is PRIVATE and has NO policies for anon/authenticated users: only the Django backend (service-role key)
-- can read/write it, and it hands students short-lived signed URLs.
insert into storage.buckets (id, name, public, file_size_limit)
values ('question-papers', 'question-papers', false, 26214400)
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit;

-- Make sure no permissive policy exists on this bucket.
do $$
declare p record;
begin
  for p in select policyname from pg_policies where schemaname = 'storage' and tablename = 'objects'
           and (qual ilike '%question-papers%' or with_check ilike '%question-papers%') loop
    execute format('drop policy %I on storage.objects', p.policyname);
  end loop;
end $$;
