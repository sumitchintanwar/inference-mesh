-- 1. Create a table for Chat Sessions (conversations)
create table chat_sessions (
  id uuid default gen_random_uuid() primary key,
  user_id uuid references auth.users(id) on delete cascade not null,
  title text,
  created_at timestamp with time zone default timezone('utc'::text, now()) not null,
  updated_at timestamp with time zone default timezone('utc'::text, now()) not null
);

-- 2. Create a table for Messages (individual turns)
create table chat_messages (
  id uuid default gen_random_uuid() primary key,
  session_id uuid references chat_sessions(id) on delete cascade not null,
  role text check (role in ('user', 'assistant')) not null,
  content text not null,
  created_at timestamp with time zone default timezone('utc'::text, now()) not null
);

-- 3. Enable Row Level Security (The "Security Signal")
alter table chat_sessions enable row level security;
alter table chat_messages enable row level security;

-- 4. Create Policies (The Logic)
-- Policy: "Users can only see their own sessions"
create policy "Users can select own sessions"
  on chat_sessions for select
  using (auth.uid() = user_id);

create policy "Users can insert own sessions"
  on chat_sessions for insert
  with check (auth.uid() = user_id);

create policy "Users can delete own sessions"
  on chat_sessions for delete
  using (auth.uid() = user_id);

-- Policy: "Users can only see messages from their own sessions"
-- Note: We check if the session belongs to the user
create policy "Users can select own messages"
  on chat_messages for select
  using (
    exists (
      select 1 from chat_sessions
      where chat_sessions.id = chat_messages.session_id
      and chat_sessions.user_id = auth.uid()
    )
  );

create policy "Users can insert own messages"
  on chat_messages for insert
  with check (
    exists (
      select 1 from chat_sessions
      where chat_sessions.id = chat_messages.session_id
      and chat_sessions.user_id = auth.uid()
    )
  );