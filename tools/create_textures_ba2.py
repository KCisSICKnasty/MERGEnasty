import os, shutil, subprocess, hashlib, json

BSARCH = r"D:\xEdit 4.1.5q\BSArch.exe"
mods = {
    "Radhorses": r"D:\Claude\Radhorses",
    "Ambitious": r"D:\Claude\Ambitious",
}

results = {}
for mod_name, mod_dir in mods.items():
    staging = f"F:\\Claude\\Build_Staging\\{mod_name}"
    data_dir = os.path.join(staging, "Data")
    output_dir = os.path.join(staging, "Output")
    
    if os.path.exists(staging):
        shutil.rmtree(staging)
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)
    
    valid_count = 0
    invalid_count = 0
    for root, dirs, files in os.walk(mod_dir):
        for f in files:
            if f.lower().endswith('.dds'):
                full = os.path.join(root, f)
                if os.path.getsize(full) == 0:
                    invalid_count += 1
                    continue
                lower = full.lower()
                idx = lower.find('\\textures\\')
                if idx >= 0:
                    rel = full[idx+1:]
                else:
                    rel = os.path.join('Textures', f)
                dest = os.path.join(data_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(full, dest)
                valid_count += 1
    
    print(f"{mod_name}: {valid_count} valid, {invalid_count} invalid (0-byte)")
    
    ba2_path = os.path.join(output_dir, f"{mod_name} - Textures.ba2")
    cmd = [BSARCH, "pack", data_dir, ba2_path, "-fo4dds"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    print(f"  BSArch exit code: {result.returncode}")
    if result.returncode != 0:
        print(f"  Error: {result.stderr[:500]}")
    
    if os.path.exists(ba2_path):
        size = os.path.getsize(ba2_path)
        h = hashlib.sha256(open(ba2_path, 'rb').read()).hexdigest()
        print(f"  Textures.ba2: {size} bytes, sha256: {h[:16]}...")
        results[mod_name] = {
            "valid_files": valid_count,
            "invalid_files": invalid_count,
            "ba2_size": size,
            "ba2_sha256": h
        }
    else:
        print(f"  FAILED: Textures.ba2 not created")
        results[mod_name] = {"error": "ba2 not created"}

manifest = {
    "mods_processed": list(mods.keys()),
    "mods_skipped": ["Queek", "BadBlood", "TheDeepEnd", "Spaceout4", "QuantumRelay", "GarrisonX1"],
    "skip_reason": "Queek has 0 valid DDS files; others have no DDS files",
    "results": results
}
with open(r"D:\Claude\Codex outputs\Texture_Harvesting_Manifest.json", "w") as f:
    json.dump(manifest, f, indent=2)
print("\nManifest written")
