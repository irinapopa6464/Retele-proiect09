# Porneste 3 noduri in ferestre separate de PowerShell
$dir = $PSScriptRoot

Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$dir'; python node.py config_node1.json"
Start-Sleep -Seconds 1
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$dir'; python node.py config_node2.json"
Start-Sleep -Seconds 1
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$dir'; python node.py config_node3.json"

Write-Host "Cele 3 noduri au fost pornite in ferestre separate."
