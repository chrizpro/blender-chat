@echo off
rem Starts the Blender Lab MCP server over HTTP for Blender Chat (Tools > MCP URL http://127.0.0.1:8000/).
rem Uses the Python environment Claude Desktop created for the Blender extension, so "uv" is not needed.
rem Blender itself also needs the "MCP" add-on enabled (it listens on port 9876 and starts with Blender).
set "MCPDIR=%APPDATA%\Claude\Claude Extensions\ant.dir.gh.blender.blender-mcp"
if not exist "%MCPDIR%\.venv\Scripts\python.exe" (
  echo Blender MCP environment not found in "%MCPDIR%".
  pause
  exit /b 1
)
cd /d "%MCPDIR%"
"%MCPDIR%\.venv\Scripts\python.exe" -m blmcp --transport http
