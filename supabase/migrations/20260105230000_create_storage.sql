insert into storage.buckets (id, name, public) 
values ('chat-assets', 'chat-assets', true)
on conflict (id) do nothing;

create policy "Public Access"
  on storage.objects for select
  using ( bucket_id = 'chat-assets' );
