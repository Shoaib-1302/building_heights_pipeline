@echo off
REM Full run, one stage after another. Every stage is resumable: if anything
REM stops, just run this file again. Edit config.yaml first.
call conda activate obh || goto :err
set CFG=config.yaml
python -m obh -c %CFG% ingest || goto :err
python -m obh -c %CFG% ee-export --watch || goto :err
echo.
echo If earth_engine.mode is "drive": wait for Google Drive for desktop to finish
echo syncing the export folder into raster_dir, then press a key.
pause
python -m obh -c %CFG% rasters-scan || goto :err
python -m obh -c %CFG% extract || goto :err
python -m obh -c %CFG% aggregate --export-buildings || goto :err
python -m obh -c %CFG% qa || goto :err
python -m obh -c %CFG% status
echo Done. Outputs are in work_dir\outputs
goto :eof
:err
echo A step failed. Read the message above, fix, and run this file again.
exit /b 1
