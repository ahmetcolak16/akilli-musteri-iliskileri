$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
try {
    $python = Join-Path $Root 'backend\.venv\Scripts\python.exe'
    if (!(Test-Path $python) -or !(Test-Path (Join-Path $Root 'backend\.env'))) { throw 'Project setup or backend .env is missing.' }
    if (Test-Path (Join-Path $Root '.runtime\processes.json')) { throw 'Run .\stop.ps1 first.' }
    # Read the same connection configuration as the application; never print credentials.
    Push-Location (Join-Path $Root 'backend')
    try {
        & $python -c "from app.config import get_settings; from psycopg.conninfo import conninfo_to_dict; d=conninfo_to_dict(get_settings().database_url or ''); assert d.get('host') == '127.0.0.1' and d.get('port','5432') == '5432' and d.get('dbname') == 'akilli_musteri', 'Unexpected database target'"
        if ($LASTEXITCODE -ne 0) { throw 'Database target verification failed.' }
    } finally { Pop-Location }
    $cmd = Get-Command psql.exe -ErrorAction SilentlyContinue
    if ($cmd) { $psql = $cmd.Source } else {
        $candidate = Get-ChildItem (Join-Path $env:ProgramFiles 'PostgreSQL') -Directory | Where-Object { Test-Path (Join-Path $_.FullName 'bin\psql.exe') } | Sort-Object Name -Descending | Select-Object -First 1
        if (!$candidate) { throw 'psql.exe not found.' }
        $psql = Join-Path $candidate.FullName 'bin\psql.exe'
    }
    $argsDb = @('-X','-w','-h','127.0.0.1','-p','5432','-U','postgres','-d','akilli_musteri','-v','ON_ERROR_STOP=1')
    $schemaCheck = @'
DO $$
DECLARE t text;
BEGIN
 IF current_database() <> 'akilli_musteri' OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet OR inet_server_port() IS DISTINCT FROM 5432 THEN
  RAISE EXCEPTION 'Unexpected database target';
 END IF;
 FOREACH t IN ARRAY ARRAY['schema_migrations','user_accounts','system_settings','experiment_runs','experiment_results','intervention_outcomes','intervention_decisions','intervention_recommendations','intervention_candidates','analysis_result_reviews','analysis_results','analysis_run_subscribers','analysis_runs','subscribers'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname=t AND c.relkind='r') THEN
   RAISE EXCEPTION 'Missing or unexpected table: %', t;
  END IF;
 END LOOP;
 IF (SELECT array_agg(version::text ORDER BY version::text) FROM public.schema_migrations) IS DISTINCT FROM ARRAY['V001','V002','V003','V004','V005']::text[] THEN
  RAISE EXCEPTION 'Unexpected migration versions';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM public.system_settings WHERE id=1) THEN
  RAISE EXCEPTION 'Missing system settings';
 END IF;
END $$;
'@
    $schemaCheck | & $psql @argsDb -f -
    if ($LASTEXITCODE -ne 0) { throw 'Schema verification failed. No data deleted.' }
    Write-Host 'This deletes ALL imported subscribers, analyses, reviews, decisions and outcomes.' -ForegroundColor Yellow
    Write-Host 'Accounts, settings, models and experiment records are preserved.'
    if ((Read-Host 'Type RESET to confirm') -cne 'RESET') { Write-Host 'Cancelled.'; exit 0 }
    # Keep backups outside the repository and use matching PostgreSQL tools.
    $pgDump = Join-Path (Split-Path $psql) 'pg_dump.exe'
    $pgRestore = Join-Path (Split-Path $psql) 'pg_restore.exe'
    if (!(Test-Path $pgDump) -or !(Test-Path $pgRestore)) { throw 'Backup tools missing. No data deleted.' }
    $backupDir = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'AMI-reset-backups'
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    $backup = Join-Path $backupDir ('akilli_musteri_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '_' + [guid]::NewGuid().ToString('N') + '.dump')
    & $pgDump -w -h 127.0.0.1 -p 5432 -U postgres -d akilli_musteri -Fc -f $backup
    if ($LASTEXITCODE -ne 0 -or !(Test-Path $backup) -or (Get-Item $backup).Length -eq 0) { throw 'Backup failed. No data deleted.' }
    & $pgRestore --list $backup | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'Backup archive validation failed. No data deleted.' }
    # Read and decompress the full archive without connecting to any database.
    & $pgRestore --file=NUL $backup
    if ($LASTEXITCODE -ne 0) { throw 'Backup content validation failed. No data deleted.' }
    Write-Host "Backup saved: $backup" -ForegroundColor Cyan
    $sql = @'
BEGIN;
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '60s';
DO $$
DECLARE t text;
BEGIN
 IF current_database() <> 'akilli_musteri' OR inet_server_addr() IS DISTINCT FROM '127.0.0.1'::inet OR inet_server_port() IS DISTINCT FROM 5432 THEN
  RAISE EXCEPTION 'Unexpected database target';
 END IF;
 FOREACH t IN ARRAY ARRAY['schema_migrations','user_accounts','system_settings','experiment_runs','experiment_results','intervention_outcomes','intervention_decisions','intervention_recommendations','intervention_candidates','analysis_result_reviews','analysis_results','analysis_run_subscribers','analysis_runs','subscribers'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relname=t AND c.relkind='r') THEN
   RAISE EXCEPTION 'Missing or unexpected table: %', t;
  END IF;
 END LOOP;
 IF (SELECT array_agg(version::text ORDER BY version::text) FROM public.schema_migrations) IS DISTINCT FROM ARRAY['V001','V002','V003','V004','V005']::text[] THEN
  RAISE EXCEPTION 'Unexpected migration versions';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM public.system_settings WHERE id=1) THEN
  RAISE EXCEPTION 'Missing system settings';
 END IF;
END $$;
TRUNCATE TABLE ONLY public.intervention_outcomes,
 ONLY public.intervention_decisions, ONLY public.intervention_recommendations,
 ONLY public.intervention_candidates, ONLY public.analysis_result_reviews,
 ONLY public.analysis_results, ONLY public.analysis_run_subscribers,
 ONLY public.analysis_runs, ONLY public.subscribers RESTART IDENTITY RESTRICT;
UPDATE public.system_settings SET
 global_reserved_budget_try = 0, global_reserved_support_slots = 0,
 global_consumed_budget_try = 0, global_consumed_support_slots = 0
 WHERE id = 1;
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM public.system_settings WHERE id = 1 AND global_reserved_budget_try = 0 AND global_consumed_budget_try = 0 AND global_reserved_support_slots = 0 AND global_consumed_support_slots = 0) THEN
  RAISE EXCEPTION 'Resource reset verification failed';
 END IF;
END $$;
COMMIT;
'@
    $sql | & $psql @argsDb -f -
    if ($LASTEXITCODE -ne 0) { throw 'Reset failed. Check PostgreSQL output; transaction is atomic.' }
    Write-Host 'Reset complete. Run .\start.ps1 and refresh the browser.' -ForegroundColor Green
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
