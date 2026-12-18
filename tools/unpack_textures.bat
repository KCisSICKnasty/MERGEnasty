@echo off
echo === unpack_textures.bat starting ===
echo Time: %date% %time%

set BSARCH=D:\Modders Resources\BSArch.exe
set SRC=D:\temporary\Claude\the_train - Textures.ba2
set OUT=D:\temporary\Claude\_texture_unpack

if not exist "%OUT%" mkdir "%OUT%"

echo === BSArch help/usage ===
"%BSARCH%" > "D:\temporary\Claude\_texture_unpack_log.txt" 2>&1

echo === Attempting unpack ===
"%BSARCH%" unpack "%SRC%" "%OUT%" >> "D:\temporary\Claude\_texture_unpack_log.txt" 2>&1

echo === Exit code: %errorlevel% === >> "D:\temporary\Claude\_texture_unpack_log.txt"

echo === Output dir listing === >> "D:\temporary\Claude\_texture_unpack_log.txt"
dir /s /b "%OUT%" >> "D:\temporary\Claude\_texture_unpack_log.txt"

echo === unpack_textures.bat finished ===
type "D:\temporary\Claude\_texture_unpack_log.txt"
