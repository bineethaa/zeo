param([string]$CredentialPath = '.deploy-credentials/team-qa-live.json')
$ErrorActionPreference = 'Stop'
$fixture = Get-Content -LiteralPath $CredentialPath -Raw | ConvertFrom-Json
if ($fixture.clinic_id -ne 'clinic_7c60d53206ac') { throw 'Dedicated QA fixture required' }
$base = 'https://api.medigenie.in/api'
$checks = [System.Collections.Generic.List[object]]::new()
$pathsByRole = @{
  doctor = @('/auth/me','/rbac/me/effective','/dashboard/doctor','/visits/today','/visits/options','/appointments','/clinic/appointments-x','/clinic/appointments-x/calendar','/encounters','/prescriptions','/followups','/clinic/followups-x','/clinic/patients-x','/billing/invoices')
  reception = @('/auth/me','/dashboard/reception','/visits/today','/visits/options','/clinic/appointments-x','/clinic/followups-x','/clinic/patients-x','/billing/invoices','/billing/template')
  admin = @('/auth/me','/dashboard/clinic','/clinic/setup-checklist','/visits/options','/clinic/doctors-x','/clinic/services-x','/clinic/reports','/billing/invoices','/billing/reports/summary')
  patient = @('/auth/me','/dashboard/patient','/appointments','/clinic/patients-x/me','/prescriptions','/followups')
}
foreach ($role in @('doctor','reception','admin','patient')) {
  $credentials = $fixture.accounts.$role
  $body = @{ email=$credentials.email; password=$credentials.password } | ConvertTo-Json -Compress
  $login = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' -Body $body -TimeoutSec 30
  $headers = @{Authorization="Bearer $($login.token)"}
  foreach ($path in $pathsByRole[$role]) {
    try { $response = Invoke-WebRequest -Uri "$base$path" -Headers $headers -TimeoutSec 30; $status = [int]$response.StatusCode }
    catch { $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 } }
    $checks.Add([pscustomobject]@{role=$role; path=$path; status=$status; expected=200})
  }
}
foreach ($path in @('/health','/readiness','/plans/public','/public/directory/clinics','/public/directory/doctors','/public/directory/locations','/public/directory/specialties')) {
  try { $response = Invoke-WebRequest -Uri "$base$path" -TimeoutSec 30; $status = [int]$response.StatusCode }
  catch { $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 } }
  $checks.Add([pscustomobject]@{role='public';path=$path;status=$status;expected=200})
}
$checks | ConvertTo-Json -Compress
