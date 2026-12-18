@echo off
set BSARCH=D:\Modders Resources\BSArch.exe
set LOG=D:\temporary\Claude\_archive_dump_log.txt

echo === Textures.ba2 dump === > "%LOG%"
"%BSARCH%" "D:\temporary\Claude\the_train - Textures.ba2" -dump >> "%LOG%" 2>&1

echo. >> "%LOG%"
echo === Textures.ba2 header hex (first 64 bytes) === >> "%LOG%"
certutil -f -encodehex "D:\temporary\Claude\the_train - Textures.ba2" "D:\temporary\Claude\_textures_hexdump.txt" >> "%LOG%" 2>&1

type "%LOG%"
