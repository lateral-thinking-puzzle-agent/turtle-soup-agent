Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$form = New-Object System.Windows.Forms.Form
$form.Text = 'LatEval - API keys (local only)'
$form.Size = New-Object System.Drawing.Size(560,290)
$form.StartPosition = 'CenterScreen'
$form.TopMost = $true
$labels = @('Player: DeepSeek official API key', 'Host: api.icloud99.cn API key')
$boxes = @()
for ($i = 0; $i -lt 2; $i++) {
    $label = New-Object System.Windows.Forms.Label
    $label.Text = $labels[$i]
    $label.Location = New-Object System.Drawing.Point(20,(20 + $i * 80))
    $label.Size = New-Object System.Drawing.Size(510,25)
    $form.Controls.Add($label)
    $box = New-Object System.Windows.Forms.TextBox
    $box.Location = New-Object System.Drawing.Point(20,(47 + $i * 80))
    $box.Size = New-Object System.Drawing.Size(500,25)
    $box.UseSystemPasswordChar = $true
    $form.Controls.Add($box)
    $boxes += $box
}
$button = New-Object System.Windows.Forms.Button
$button.Text = 'Save locally'
$button.Location = New-Object System.Drawing.Point(380,200)
$button.Size = New-Object System.Drawing.Size(140,30)
$button.Add_Click({
    if ([string]::IsNullOrWhiteSpace($boxes[0].Text) -or [string]::IsNullOrWhiteSpace($boxes[1].Text)) { return }
    $path = Join-Path (Split-Path $PSScriptRoot -Parent) '.env'
    $updates = [ordered]@{
        LATEVAL_GPT35_API_KEY = $boxes[0].Text.Trim()
        LATEVAL_GPT35_BASE_URL = 'https://api.deepseek.com'
        LATEVAL_GPT35_MODEL = 'deepseek-v4-flash'
        LATEVAL_GPT4_API_KEY = $boxes[1].Text.Trim()
        LATEVAL_GPT4_BASE_URL = 'https://api.icloud99.cn/v1'
        LATEVAL_GPT4_MODEL = 'gpt-5.6-terra'
        LATEVAL_TIMEOUT = '180'
        LATEVAL_MAX_RETRIES = '2'
    }
    $lines = @()
    if (Test-Path -LiteralPath $path) {
        $lines = @(Get-Content -LiteralPath $path | Where-Object {
            $name = ($_ -split '=',2)[0].Trim()
            -not $updates.Contains($name)
        })
    }
    foreach ($entry in $updates.GetEnumerator()) { $lines += "$($entry.Key)=$($entry.Value)" }
    [IO.File]::WriteAllLines($path, $lines, [Text.UTF8Encoding]::new($false))
    $form.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $form.Close()
})
$form.Controls.Add($button)
$form.AcceptButton = $button
[void]$form.ShowDialog()
$form.Dispose()
