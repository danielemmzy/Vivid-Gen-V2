# Host-side runner for scripts/bench_director_models.py.
# The API's .env targets the Docker service hostname (`postgres`), so a
# host run needs the published port instead. Read-only either way.
$env:DATABASE_URL = 'postgresql+asyncpg://postgres:postgres@localhost:5432/vividgen'
$env:OPENAI_BASE_URL = 'https://openrouter.ai/api/v1'

Push-Location 'C:\Users\SAMSUNG\Documents\Vivid-Gen-V2\backend'
try {
  & 'C:\Users\SAMSUNG\Documents\Vivid-Gen-V2\.venv\Scripts\python.exe' 'scripts\bench_director_models.py' @args
} finally {
  Pop-Location
}
