use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{fs, collections::VecDeque, io::{Read, BufRead, BufReader, Write}, path::PathBuf, process::{Child, Command, Stdio}, sync::Mutex, thread, time::{Duration, Instant}};
use tauri::{AppHandle, Emitter, Manager, State};

const DEFAULT_MODEL:&str="nemotron-3.5-bolt:e4b";
const Q4_MODEL:&str="nemotron-3.5-bolt:e4b-q4_K_M";
struct AppState{engine:Mutex<Option<Child>>,ollama:Mutex<Option<Child>>}
#[derive(Serialize)] struct Status{ollama_online:bool,models:Vec<String>,running:bool,message:String}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct StartOptions {
    model: String,
    vram_profile: String,
    thinking_mode: bool,
    incorrect_rate: u8,
    context: u32,
    adaptive: bool,
}
#[derive(Serialize,Clone)] struct Progress{stage:String,percent:u8,label:String,done:bool,error:Option<String>}
fn emit(app:&AppHandle,stage:&str,percent:u8,label:&str,done:bool,error:Option<String>){let _=app.emit("setup-progress",Progress{stage:stage.into(),percent,label:label.into(),done,error});}
fn setup_log(app:&AppHandle,line:impl Into<String>){let _=app.emit("setup-log",line.into());}

// Resolve a real Python 3.11+ interpreter, not the Windows Store alias.
fn python_exe() -> Result<PathBuf, String> {
    // Faster-Whisper depends on ONNX Runtime. Pin the supported Python 3.13
    // interpreter rather than accepting a newer PATH default such as 3.15.
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Some(local) = std::env::var_os("LOCALAPPDATA") {
        candidates.push(PathBuf::from(local).join("Programs/Python/Python313/python.exe"));
    }
    if let Some(programs) = std::env::var_os("ProgramFiles") {
        candidates.push(PathBuf::from(programs).join("Python313/python.exe"));
    }
    for candidate in candidates {
        let output = Command::new(&candidate)
            .args(["-c", "import sys; assert sys.version_info[:2] == (3,13); print(sys.executable)"])
            .creation_flags(0x08000000).output();
        if let Ok(out) = output {
            if out.status.success() {
                let value = String::from_utf8_lossy(&out.stdout).trim().to_string();
                if !value.is_empty() { return Ok(PathBuf::from(value)); }
            }
        }
    }
    let output = Command::new("py").args(["-3.13", "-c",
        "import sys; assert sys.version_info[:2] == (3,13); print(sys.executable)"])
        .creation_flags(0x08000000).output();
    if let Ok(out) = output {
        if out.status.success() {
            let value = String::from_utf8_lossy(&out.stdout).trim().to_string();
            if !value.is_empty() { return Ok(PathBuf::from(value)); }
        }
    }
    Err("Python 3.13 x64 is required for Faster-Whisper/ONNX Runtime".into())
}

fn ensure_python(app: &AppHandle) -> Result<PathBuf, String> {
    if let Ok(path) = python_exe() {
        setup_log(app, format!("[Python] Found Python: {}", path.display()));
        emit(app, "python", 100, "Python 3.11+ ready", true, None);
        return Ok(path);
    }
    setup_log(app, "[Python] Python 3.11+ missing. Installing through winget...");
    emit(app, "python", 10, "Installing Python with winget...", false, None);
    let result = Command::new("winget").args(["install", "--id", "Python.Python.3.13", "-e", "--source", "winget", "--accept-package-agreements", "--accept-source-agreements", "--silent", "--disable-interactivity"])
        .creation_flags(0x08000000).output()
        .map_err(|e| format!("winget could not start: {e}. Install Python 3.11+ manually."))?;
    for line in String::from_utf8_lossy(&result.stdout).lines() { setup_log(app, format!("[winget] {line}")); }
    for line in String::from_utf8_lossy(&result.stderr).lines() { setup_log(app, format!("[winget] {line}")); }
    if !result.status.success() { return Err(format!("winget Python installation failed: {}", result.status)); }
    let path = python_exe().map_err(|e| format!("winget completed but Python is not discoverable: {e}"))?;
    emit(app, "python", 100, "Python installed and verified", true, None);
    setup_log(app, format!("[Python] Verified {}", path.display()));
    Ok(path)
}

// Runs in run_setup's blocking worker; no installer console is displayed.
fn ensure_video_dependencies(app: &AppHandle, python: &std::path::Path) -> Result<(), String> {
    let deps = [
        ("yt_dlp", "yt-dlp>=2025.1.0"),
        ("faster_whisper", "faster-whisper>=1.1.0"),
        ("imageio_ffmpeg", "imageio-ffmpeg>=0.5.1"),
    ];
    emit(app, "python", 75, "Checking video transcription dependencies", false, None);
    let mut missing: Vec<&str> = Vec::new();
    for (module, package) in deps {
        let probe = Command::new(python)
            .args(["-c", "import importlib.util,sys;sys.exit(0 if importlib.util.find_spec(sys.argv[1]) else 1)", module])
            .creation_flags(0x08000000).output()
            .map_err(|e| format!("Could not check {module}: {e}"))?;
        if probe.status.success() {
            setup_log(app, format!("[Video] {package} already installed."));
        } else {
            setup_log(app, format!("[Video] Missing {package}; installing silently..."));
            missing.push(package);
        }
    }
    if !missing.is_empty() {
        emit(app, "python", 82, "Installing missing video transcription packages", false, None);
        let mut command = Command::new(python);
        command.args(["-m", "pip", "install", "--disable-pip-version-check", "--quiet"]);
        command.args(&missing);
        let result = command.creation_flags(0x08000000).output()
            .map_err(|e| format!("Could not install video dependencies: {e}"))?;
        if !result.status.success() {
            let error = String::from_utf8_lossy(&result.stderr);
            return Err(format!("Video transcription dependency installation failed: {}: {}", result.status, error.chars().take(700).collect::<String>()));
        }
    }
    for (module, _) in deps {
        let check = Command::new(python)
            .args(["-c", "import importlib;import sys;importlib.import_module(sys.argv[1])", module])
            .creation_flags(0x08000000).output()
            .map_err(|e| format!("Could not verify {module}: {e}"))?;
        if !check.status.success() {
            return Err(format!("Video transcription dependency {module} failed import verification: {}", String::from_utf8_lossy(&check.stderr)));
        }
    }
    setup_log(app, "[Video] yt-dlp, faster-whisper, and imageio-ffmpeg verified.");
    emit(app, "python", 95, "Video transcription dependencies ready", false, None);
    Ok(())
}

fn install_python_runtime(app: &AppHandle) -> Result<(), String> {
    setup_log(app, "[Python] Checking and installing required automation/UI packages...");
    let python = ensure_python(app)?;
    let packages = ["customtkinter>=5.2.2", "patchright>=1.50.0", "playwright>=1.50.0", "youtube-transcript-api>=1.0.0", "Pillow>=10.0.0", "psutil>=5.9.0"];
    let mut command = Command::new(&python);
    command.args(["-m", "pip", "install", "--disable-pip-version-check"]);
    command.args(packages);
    let output = command.creation_flags(0x08000000).output()
        .map_err(|e| format!("Could not start Python package installer: {e}"))?;
    for line in String::from_utf8_lossy(&output.stdout).lines() { setup_log(app, format!("[pip] {line}")); }
    for line in String::from_utf8_lossy(&output.stderr).lines() { setup_log(app, format!("[pip] {line}")); }
    if !output.status.success() { return Err(format!("Python dependency installation failed with {}", output.status)); }

    ensure_video_dependencies(app, &python)?;

    setup_log(app, "[Browser] Installing Patchright Chromium runtime...");
    let patchright = Command::new(&python).args(["-m", "patchright", "install", "chromium"])
        .creation_flags(0x08000000).output().map_err(|e| format!("Could not start Patchright browser installer: {e}"))?;
    if !patchright.status.success() {
        setup_log(app, "[Browser] Patchright browser install failed; trying Playwright Chromium...");
        let playwright = Command::new(&python).args(["-m", "playwright", "install", "chromium"])
            .creation_flags(0x08000000).output().map_err(|e| format!("Could not start Playwright browser installer: {e}"))?;
        if !playwright.status.success() {
            return Err(format!("Chromium installation failed. Patchright: {}; Playwright: {}",
                String::from_utf8_lossy(&patchright.stderr), String::from_utf8_lossy(&playwright.stderr)));
        }
    }
    setup_log(app, "[Python] Required packages and Chromium runtime are ready.");
    emit(app, "python", 100, "Python packages and Chromium runtime ready", true, None);
    Ok(())
}
fn app_dir(app:&AppHandle)->Result<PathBuf,String>{let p=app.path().app_data_dir().map_err(|e|e.to_string())?;fs::create_dir_all(&p).map_err(|e|e.to_string())?;Ok(p)}
fn online()->bool{ureq::get("http://127.0.0.1:11434/api/tags").timeout(Duration::from_millis(700)).call().is_ok()}
fn models()->Vec<String>{ureq::get("http://127.0.0.1:11434/api/tags").timeout(Duration::from_secs(2)).call().ok().and_then(|r|r.into_json::<Value>().ok()).and_then(|v|v["models"].as_array().cloned()).unwrap_or_default().iter().filter_map(|m|m["name"].as_str().map(str::to_string)).collect()}
fn ollama_exe()->Option<PathBuf>{
 if let Ok(o)=Command::new("where").arg("ollama.exe").creation_flags(0x08000000).output(){if o.status.success(){if let Some(s)=String::from_utf8_lossy(&o.stdout).lines().next(){return Some(PathBuf::from(s.trim()))}}}
 std::env::var_os("LOCALAPPDATA").map(PathBuf::from).map(|p|p.join("Programs/Ollama/ollama.exe")).filter(|p|p.exists())
}
fn wait_online(seconds:u64)->bool{let until=Instant::now()+Duration::from_secs(seconds);while Instant::now()<until{if online(){return true}thread::sleep(Duration::from_millis(400));}false}
fn launch_ollama_inner(state:&AppState)->Result<(),String>{if online(){return Ok(())}let exe=ollama_exe().ok_or("Ollama executable not found")?;let child=Command::new(exe).arg("serve").stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).creation_flags(0x08000000).spawn().map_err(|e|e.to_string())?;*state.ollama.lock().unwrap()=Some(child);if wait_online(15){Ok(())}else{Err("Ollama did not become ready".to_string())}}
fn install_ollama(app:&AppHandle)->Result<(),String>{
 setup_log(app,"[Ollama] Installer not found. Starting download.");
 emit(app,"ollama",5,"Downloading Ollama installer…",false,None);
 // A unique filename avoids Windows error 32 when an older installer is still locked by Defender or another setup process.
 let unique=format!("Wiseman-OllamaSetup-{}-{}.exe",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis());
 let tmp=std::env::temp_dir().join(unique);
 setup_log(app,format!("[Ollama] Download target: {}",tmp.display()));
 let resp=ureq::get("https://ollama.com/download/OllamaSetup.exe").timeout(Duration::from_secs(600)).call().map_err(|e|format!("Ollama download failed: {e}"))?;
 let total=resp.header("content-length").and_then(|x|x.parse::<u64>().ok()).unwrap_or(0);
 let mut reader=resp.into_reader();
 let mut file=fs::OpenOptions::new().write(true).create_new(true).open(&tmp).map_err(|e|format!("Could not create installer {}: {e}",tmp.display()))?;
 let mut buf=[0u8;65536];let mut got=0u64;
 loop{let n=reader.read(&mut buf).map_err(|e|e.to_string())?;if n==0{break}file.write_all(&buf[..n]).map_err(|e|e.to_string())?;got+=n as u64;if total>0{let pct=(5+(got*70/total) as u8).min(75);emit(app,"ollama",pct,&format!("Downloading Ollama… {}%",pct),false,None)}}
 file.flush().map_err(|e|e.to_string())?;
 drop(file); // Critical on Windows: close our file handle before executing the installer.
 setup_log(app,format!("[Ollama] Download complete: {} bytes",got));
 emit(app,"ollama",80,"Installing Ollama silently…",false,None);
 setup_log(app,"[Ollama] Running unattended installer with /VERYSILENT. This can take a minute.");
 let status=Command::new(&tmp).args(["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).creation_flags(0x08000000).status().map_err(|e|format!("Could not start Ollama installer: {e}"))?;
 setup_log(app,format!("[Ollama] Installer exit status: {status}"));
 // Antivirus may retain a short-lived handle. Cleanup is best-effort and must never fail setup.
 for _ in 0..5{match fs::remove_file(&tmp){Ok(_)=>break,Err(e) if e.raw_os_error()==Some(32)=>thread::sleep(Duration::from_millis(500)),Err(_)=>break}}
 if !status.success(){return Err(format!("Ollama installer exited with {status}"))}
 emit(app,"ollama",100,"Ollama installed",true,None);setup_log(app,"[Ollama] Installation complete.");Ok(())
}
fn pull_with_progress(app:&AppHandle,model:&str,base:u8,span:u8)->Result<(),String>{let resp=ureq::post("http://127.0.0.1:11434/api/pull").timeout(Duration::from_secs(7200)).send_json(json!({"name":model,"stream":true})).map_err(|e|e.to_string())?;let reader=BufReader::new(resp.into_reader());for line in reader.lines().map_while(Result::ok){if let Ok(v)=serde_json::from_str::<Value>(&line){let completed=v["completed"].as_u64().unwrap_or(0);let total=v["total"].as_u64().unwrap_or(0);let p=if total>0{base+((completed*span as u64/total) as u8).min(span)}else{base};emit(app,"models",p,&format!("{} · {}",model,v["status"].as_str().unwrap_or("downloading")),false,None)}}Ok(())}

#[derive(Deserialize)]
struct SetupCredentials { username: String, password: String, provider: Option<String>, openrouter_model: Option<String>, openrouter_api_key: Option<String>, orcarouter_model: Option<String>, orcarouter_api_key: Option<String> }
#[tauri::command]
fn first_launch_status(app: AppHandle) -> Result<bool, String> {
    // NSIS writes this marker into the same Tauri AppData directory on every
    // install, including overwrite installs. No marker means setup is complete.
    let marker = app_dir(&app)?.join("setup-required.flag");
    Ok(!marker.exists())
}
#[tauri::command]
async fn save_setup(app: AppHandle, credentials: SetupCredentials) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let python = python_exe()?;
        let mut child = Command::new(python).arg(py(&app)?).arg("save-setup")
            .env("WISEMAN_DATA_DIR", app_dir(&app)?)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
            .creation_flags(0x08000000).spawn().map_err(|e| e.to_string())?;
        let payload = serde_json::to_vec(&json!({
            "username": credentials.username,
            "password": credentials.password,
            "provider": credentials.provider,
            "openrouter_model": credentials.openrouter_model,
            "openrouter_api_key": credentials.openrouter_api_key,
            "orcarouter_model": credentials.orcarouter_model,
            "orcarouter_api_key": credentials.orcarouter_api_key
        })).map_err(|e| e.to_string())?;
        child.stdin.take().ok_or_else(|| "Could not open setup input".to_string())?.write_all(&payload).map_err(|e| e.to_string())?;
        let out = child.wait_with_output().map_err(|e| e.to_string())?;
        if !out.status.success() { return Err(String::from_utf8_lossy(&out.stderr).into_owned()); }
        let marker = app_dir(&app)?.join("setup-required.flag");
        if marker.exists() {
            fs::remove_file(&marker).map_err(|e| format!("Setup was saved but the first-run marker could not be removed: {e}"))?;
        }
        fs::write(app_dir(&app)?.join("setup-complete.flag"), b"setup-complete-v4
")
            .map_err(|e| format!("Could not write setup completion marker: {e}"))?;
        Ok(())
    }).await.map_err(|e| e.to_string())?
}
#[derive(Deserialize)] struct ProviderSettings { model: String, key: String, provider: Option<String> }
#[tauri::command]
async fn save_provider(app: AppHandle, settings: ProviderSettings) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        let mut child=Command::new(python_exe()?).arg(py(&app)?).arg("save-provider")
            .env("WISEMAN_DATA_DIR",app_dir(&app)?)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
            .creation_flags(0x08000000).spawn().map_err(|e|e.to_string())?;
        let payload=serde_json::to_vec(&json!({"model":settings.model,"key":settings.key,"provider":settings.provider.unwrap_or_else(|| "openrouter".into())})).map_err(|e|e.to_string())?;
        child.stdin.take().ok_or("Provider input unavailable")?.write_all(&payload).map_err(|e|e.to_string())?;
        let result=child.wait_with_output().map_err(|e|e.to_string())?;
        if !result.status.success(){return Err(String::from_utf8_lossy(&result.stderr).into_owned());}
        Ok(())
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
async fn provider_status(app: AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || bridge(&app,"provider-status")).await.map_err(|e|e.to_string())?
}
#[tauri::command]
async fn openrouter_models(app: AppHandle) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || bridge(&app,"openrouter-models")).await.map_err(|e|e.to_string())?
}
#[tauri::command] fn system_status(state:State<AppState>)->Status{let m=models();let ready=online();Status{ollama_online:ready,models:m,running:state.engine.lock().unwrap().as_mut().map(|c|c.try_wait().ok().flatten().is_none()).unwrap_or(false),message:if ready{"Ollama is ready".into()}else{"Ollama is offline".into()}}}
#[tauri::command]
async fn run_setup(app: AppHandle) -> Result<(), String> {
    // All network, installer, process-start, and model-pull work is kept off the
    // WebView/event thread. AppState is resolved from AppHandle inside the worker,
    // avoiding the previous raw-pointer State handoff.
    tauri::async_runtime::spawn_blocking(move || {
        setup_log(&app, "[Setup] Startup repair worker started.");
        install_python_runtime(&app)?;
        emit(&app, "ollama", 2, "Checking Ollama installation…", false, None);

        if ollama_exe().is_none() {
            setup_log(&app, "[Ollama] Ollama is not installed.");
            install_ollama(&app)?;
        } else {
            emit(&app, "ollama", 70, "Ollama found. Starting service…", false, None);
            setup_log(&app, "[Ollama] Existing installation found.");
        }

        let state = app.state::<AppState>();
        setup_log(&app, "[Ollama] Starting background service...");
        launch_ollama_inner(state.inner())?;
        if !wait_online(20) {
            return Err("Ollama was started but its API did not become available on 127.0.0.1:11434".to_string());
        }
        emit(&app, "ollama", 100, "Ollama installed and running", true, None);
        setup_log(&app, "[Ollama] API is online at 127.0.0.1:11434.");

        let mut have = models();
        if !have.iter().any(|m| m == DEFAULT_MODEL) {
            setup_log(&app, format!("[Model] Missing {DEFAULT_MODEL}. Downloading now..."));
            pull_with_progress(&app, DEFAULT_MODEL, 0, 50)?;
        } else {
            emit(&app, "models", 50, "Nemotron E4B ready", false, None);
            setup_log(&app, format!("[Model] {DEFAULT_MODEL} is installed."));
        }

        have = models();
        if !have.iter().any(|m| m == Q4_MODEL) {
            setup_log(&app, format!("[Model] Missing {Q4_MODEL}. Downloading now..."));
            pull_with_progress(&app, Q4_MODEL, 50, 50)?;
        } else {
            setup_log(&app, format!("[Model] {Q4_MODEL} is installed."));
        }

        have = models();
        let default_ready = have.iter().any(|m| m == DEFAULT_MODEL);
        let q4_ready = have.iter().any(|m| m == Q4_MODEL);
        if !default_ready || !q4_ready {
            return Err(format!("Model verification failed. Default ready: {default_ready}; Q4_K_M ready: {q4_ready}"));
        }
        emit(&app, "models", 100, "Both Nemotron models installed", true, None);
        setup_log(&app, "[Setup] Runtime repair completed successfully.");
        Ok(())
    }).await.map_err(|e| format!("Startup repair task failed: {e}"))?
}
#[tauri::command] fn launch_ollama(state:State<AppState>)->Result<(),String>{launch_ollama_inner(state.inner())}
#[tauri::command]
fn export_logs(app: AppHandle, content: String) -> Result<String, String> {
    // AppData is guaranteed by Tauri, unlike the conventional Downloads directory.
    // Prefer the actual Windows Downloads known-folder path, including redirection.
    let downloads = if cfg!(windows) {
        Command::new("powershell").args(["-NoProfile", "-NonInteractive", "-Command",
            "(Get-ItemProperty 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\User Shell Folders' -Name '{374DE290-123F-4565-9164-39C4925E467B}' -ErrorAction SilentlyContinue).'{374DE290-123F-4565-9164-39C4925E467B}'"])
            .creation_flags(0x08000000).output().ok().filter(|o|o.status.success())
            .and_then(|o| {
                let raw=String::from_utf8_lossy(&o.stdout).trim().to_string();
                if raw.is_empty(){None}else{
                    let expanded=std::env::vars().fold(raw,|v,(k,val)|v.replace(&format!("%{k}%"),&val));
                    Some(PathBuf::from(expanded))
                }
            })
    } else { None };
    let conventional=std::env::var_os("USERPROFILE").or_else(||std::env::var_os("HOME"))
        .map(|p|PathBuf::from(p).join("Downloads"));
    let fallback=app_dir(&app)?.join("exported-logs");
    let mut chosen=None;
    for dir in [downloads,conventional,Some(fallback)] .into_iter().flatten() {
        if fs::create_dir_all(&dir).is_ok() { chosen=Some(dir);break; }
    }
    let dir=chosen.ok_or("Could not create a log export directory")?;
    let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
        .map_err(|e|e.to_string())?.as_millis();
    let path=dir.join(format!("wiseman-live-activity-{stamp}.log"));
    fs::write(&path,content.as_bytes()).map_err(|e|format!("Could not write log to {}: {e}",path.display()))?;
    let metadata=fs::metadata(&path).map_err(|e|format!("Log verification failed: {e}"))?;
    if metadata.len()!=content.len() as u64 { return Err("Exported log size does not match the source".into()); }
    Ok(path.to_string_lossy().into_owned())
}


#[tauri::command]
fn export_page_bundle(app: AppHandle) -> Result<String,String>{
    let home=std::env::var_os("USERPROFILE").or_else(||std::env::var_os("HOME")).ok_or("Home not found")?;
    let dir=PathBuf::from(home).join("Downloads");
    fs::create_dir_all(&dir).map_err(|e|e.to_string())?;
    let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_err(|e|e.to_string())?.as_millis();
    let out=dir.join(format!("wiseman-page-export-{}.zip",stamp));
    let script=py(&app)?.with_file_name("page_export.py");
    let data=app_dir(&app)?;
    let output=Command::new(python_exe()?).arg(&script).arg(&out).arg(data)
        .env("PYTHONUTF8","1").creation_flags(0x08000000)
        .output().map_err(|e|format!("Page capture could not start: {e}"))?;
    if !output.status.success(){
        let _=fs::remove_file(&out);
        return Err(format!("Page export failed: {}",String::from_utf8_lossy(&output.stderr)));
    }
    if !out.is_file(){return Err("Page capture reported success but created no ZIP".into());}
    Ok(out.to_string_lossy().into_owned())
}

#[tauri::command]
async fn export_diagnostic_pack(app: AppHandle, content: String) -> Result<String,String> {
    tauri::async_runtime::spawn_blocking(move || {
        // Preserve the original log, page and diagnostics export functions unchanged.
        let log = export_logs(app.clone(), content)?;
        let page = export_page_bundle(app.clone())?;
        let diag = bridge(&app, "diagnostics")
            .ok().and_then(|v| v["path"].as_str().map(str::to_owned));
        let data = app_dir(&app)?;
        let out = PathBuf::from(&log).with_file_name(format!("wiseman-diagnostic-pack-{}.zip",
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default().as_millis()));
        // Use Python's standard zipfile library; no additional Rust dependencies.
        let code = r#"import json,sys,zipfile,pathlib
out,log,page,diag,data=sys.argv[1:]
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
    for name,source in [('live-activity.log',log),('page-export.zip',page),('engine-diagnostics.zip',diag)]:
        if source and pathlib.Path(source).is_file(): z.write(source,name)
    audit=pathlib.Path(data)/'network-audit.jsonl'
    if audit.is_file(): z.write(audit,'network-audit.jsonl')
    trace=pathlib.Path(data)/'decision-trace.jsonl'
    if trace.is_file(): z.write(trace,'decision-trace.jsonl')
    # Include the most recent live-session failure snapshot as well as the fresh bridge snapshot.
    diagnostics_dir=pathlib.Path(data)/'diagnostics'
    recent=sorted(diagnostics_dir.glob('wiseman-diagnostic-*.zip'),key=lambda p:p.stat().st_mtime,reverse=True) if diagnostics_dir.is_dir() else []
    if recent:
        z.write(recent[0],'last-session-engine-diagnostics.zip')
    z.writestr('README.txt','Wiseman diagnostic pack: original log and page export, engine diagnostics, and per-decision evidence/action trace if available. Page export is automatically captured from the Chrome LMS tab via CDP; export fails explicitly if capture is unavailable. Review before sharing: page text and logs may contain personal information. Native model hidden reasoning is not captured.')
with zipfile.ZipFile(out) as z:
    assert z.testzip() is None
"#;
        let output = Command::new(python_exe()?).arg("-c").arg(code)
            .arg(&out).arg(&log).arg(&page).arg(diag.unwrap_or_default()).arg(&data)
            .creation_flags(0x08000000).output().map_err(|e|e.to_string())?;
        if !output.status.success() { return Err(format!("Diagnostic ZIP creation failed: {}",String::from_utf8_lossy(&output.stderr))); }
        if !out.is_file() { return Err("Diagnostic ZIP was not created".into()); }
        // The legacy exporters write individual files. Keep their implementation,
        // but remove those temporary outputs after the combined ZIP is verified.
        let _ = fs::remove_file(&log);
        let _ = fs::remove_file(&page);
        Ok(out.to_string_lossy().into_owned())
    }).await.map_err(|e|e.to_string())?
}
#[tauri::command]
fn network_audit(app: AppHandle) -> Result<Value, String> {
    let path = app_dir(&app)?.join("network-audit.jsonl");
    if !path.exists() { return Ok(json!({"events":[],"message":"No audit captured yet. Launch a session first."})); }
    let file = fs::File::open(path).map_err(|e|e.to_string())?;
    let mut recent: VecDeque<Value> = VecDeque::with_capacity(300);
    for line in BufReader::new(file).lines() {
        let line = line.map_err(|e|e.to_string())?;
        if let Ok(event) = serde_json::from_str::<Value>(&line) {
            if recent.len() == 300 { recent.pop_front(); }
            recent.push_back(event);
        }
    }
    let events: Vec<Value> = recent.into_iter().rev().collect();
    Ok(json!({"events":events,"message":"Metadata only; most recent 300 events"}))
}
#[tauri::command]
fn clear_network_audit(app: AppHandle) -> Result<(), String> {
    fs::write(app_dir(&app)?.join("network-audit.jsonl"), "").map_err(|e|e.to_string())
}
#[tauri::command]
fn open_diagnostic_location(path: String) -> Result<(), String> {
    let file=PathBuf::from(&path);
    if !file.is_file() || !file.file_name().and_then(|n|n.to_str()).map(|n|n.starts_with("wiseman-diagnostic-pack-") && n.ends_with(".zip")).unwrap_or(false) {
        return Err("Diagnostic ZIP not found".into());
    }
    Command::new("explorer.exe").arg(format!("/select,{}",file.display()))
        .creation_flags(0x08000000).spawn().map_err(|e|e.to_string())?;
    Ok(())
}
#[tauri::command]
fn open_log_location(path: String) -> Result<(), String> {
    let file=PathBuf::from(&path);
    if !file.is_file() || !file.file_name().and_then(|n|n.to_str()).map(|n|n.starts_with("wiseman-live-activity-") && n.ends_with(".log")).unwrap_or(false) {
        return Err("The exported log file could not be found".into());
    }
    Command::new("explorer.exe").arg(format!("/select,{}",file.display()))
        .creation_flags(0x08000000).spawn().map_err(|e|format!("Could not open Explorer: {e}"))?;
    Ok(())
}
#[tauri::command]
fn open_data_dir(app: AppHandle) -> Result<(), String> {
    let dir = app_dir(&app)?;
    Command::new("explorer.exe")
        .arg(&dir)
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .creation_flags(0x08000000)
        .spawn().map_err(|e| format!("Could not open {}: {e}", dir.display()))?;
    Ok(())
}

#[tauri::command]
fn clear_memory(app: AppHandle) -> Result<Value, String> {
    let path = app_dir(&app)?.join("ui_memory.json");
    let mut memory: Value = if path.exists() {
        serde_json::from_str(&fs::read_to_string(&path).map_err(|e| e.to_string())?).unwrap_or(json!({}))
    } else { json!({}) };
    memory["completed_items"] = json!([]);
    memory["progress_registry"] = json!({"themes": {}});
    memory["theme_verification"] = json!({});
    memory["locked_items"] = json!({});
    memory["quarantined_items"] = json!({});
    memory["lesson_log"] = json!([]);
    let tmp = path.with_extension("tmp");
    fs::write(&tmp, serde_json::to_vec_pretty(&memory).map_err(|e| e.to_string())?).map_err(|e| e.to_string())?;
    fs::rename(&tmp, &path).map_err(|e| e.to_string())?;
    Ok(memory)
}
#[tauri::command] fn load_memory(app:AppHandle)->Result<Value,String>{let p=app_dir(&app)?.join("ui_memory.json");if !p.exists(){return Ok(json!({}))}serde_json::from_str(&fs::read_to_string(p).map_err(|e|e.to_string())?).map_err(|e|e.to_string())}
fn py(app:&AppHandle)->Result<PathBuf,String>{Ok(app.path().resource_dir().map_err(|e|e.to_string())?.join("engine/tauri_bridge.py"))}
fn bridge(app:&AppHandle,arg:&str)->Result<Value,String>{let script=py(app)?;let data=app_dir(app)?;let configure=|cmd:&mut Command|{cmd.arg(&script).arg(arg).env("WISEMAN_DATA_DIR",&data).env("PYTHONUTF8","1").env("PYTHONIOENCODING","utf-8:backslashreplace").creation_flags(0x08000000);};let mut primary=Command::new(python_exe()?);configure(&mut primary);let o=primary.output().map_err(|e|e.to_string())?;if !o.status.success(){return Err(String::from_utf8_lossy(&o.stderr).into())}serde_json::from_slice(&o.stdout).map_err(|e|e.to_string())}
#[tauri::command] async fn hardware_info(app:AppHandle)->Result<Value,String>{tauri::async_runtime::spawn_blocking(move||bridge(&app,"hardware")).await.map_err(|e|e.to_string())?}
#[tauri::command] async fn diagnostics(app:AppHandle)->Result<Value,String>{tauri::async_runtime::spawn_blocking(move||bridge(&app,"diagnostics")).await.map_err(|e|e.to_string())?}
#[tauri::command] fn release_vram(model:String)->Result<(),String>{ureq::post("http://127.0.0.1:11434/api/generate").timeout(Duration::from_secs(20)).send_json(json!({"model":model,"prompt":"","stream":false,"keep_alive":0})).map_err(|e|e.to_string())?;Ok(())}
#[tauri::command]
fn start_engine(app: AppHandle, state: State<AppState>, options: StartOptions) -> Result<(), String> {
    // Reap a previous process that exited naturally or was killed before allowing a restart.
    {
        let mut slot = state.engine.lock().map_err(|e| e.to_string())?;
        if let Some(child) = slot.as_mut() {
            match child.try_wait().map_err(|e| e.to_string())? {
                Some(_) => { slot.take(); }
                None => return Err("Session already running".into()),
            }
        }
    }
    let python = python_exe()?;
    let mut command = Command::new(python);
    command.arg("-u");
    command.arg(py(&app)?).arg("run")
        .arg("--model").arg(&options.model)
        .arg("--vram-profile").arg(&options.vram_profile)
        .arg("--context").arg(options.context.to_string())
        .env("WISEMAN_ADAPTIVE_CONTEXT", if options.adaptive {"1"} else {"0"})
        .arg("--incorrect-rate").arg(options.incorrect_rate.to_string())
        .arg(if options.thinking_mode { "--thinking" } else { "--no-thinking" })
        .env("WISEMAN_DATA_DIR", app_dir(&app)?)
        .env("PYTHONUNBUFFERED", "1")
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8:backslashreplace")
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .creation_flags(0x08000000);
    let mut child = command.spawn().map_err(|e| format!("Python 3 is required: {e}"))?;
    let pid = child.id();
    let _ = app.emit("engine-log", format!("[Launcher] Engine process started (PID {pid})."));
    let _ = app.emit("engine-log", format!("[Launcher] Model: {} | Context: {} | Profile: {}", options.model, options.context, options.vram_profile));
    if let Some(output) = child.stdout.take() {
        let handle = app.clone();
        thread::spawn(move || {
            for line in BufReader::new(output).lines() {
                match line {
                    Ok(line) if !line.trim().is_empty() => { let _ = handle.emit("engine-log", line); }
                    Ok(_) => {}
                    Err(e) => { let _ = handle.emit("engine-log", format!("[stdout read error] {e}")); break; }
                }
            }
        });
    }
    if let Some(errors) = child.stderr.take() {
        let handle = app.clone();
        thread::spawn(move || {
            for line in BufReader::new(errors).lines() {
                match line {
                    Ok(line) if !line.trim().is_empty() => { let _ = handle.emit("engine-log", format!("[stderr] {line}")); }
                    Ok(_) => {}
                    Err(e) => { let _ = handle.emit("engine-log", format!("[stderr read error] {e}")); break; }
                }
            }
        });
    }
    *state.engine.lock().map_err(|e| e.to_string())? = Some(child);
    Ok(())
}
#[tauri::command]
fn stop_engine(state: State<AppState>) -> Result<(), String> {
    let child = state.engine.lock().map_err(|e| e.to_string())?.take();
    if let Some(mut child) = child {
        let _ = child.kill();
        // Waiting reaps the process handle. Without this, a rapid second launch can see stale state.
        let _ = child.wait();
    }
    Ok(())
}
#[tauri::command]
fn close_app(app: AppHandle, state: State<AppState>) {
    // Clean up synchronously, then terminate the Tauri event loop. This does not
    // depend on WebView window.close semantics or a later Exit event.
    shutdown(state.inner());
    app.exit(0);
}
fn shutdown(s:&AppState){if let Some(mut c)=s.engine.lock().unwrap().take(){let _=c.kill();}if let Some(mut c)=s.ollama.lock().unwrap().take(){let _=c.kill();}let _=Command::new("taskkill").args(["/F","/IM","ollama.exe"]).creation_flags(0x08000000).output();}
#[cfg_attr(mobile,tauri::mobile_entry_point)] pub fn run(){let app=tauri::Builder::default().manage(AppState{engine:Mutex::new(None),ollama:Mutex::new(None)}).invoke_handler(tauri::generate_handler![system_status,first_launch_status,save_setup,save_provider,provider_status,openrouter_models,run_setup,launch_ollama,open_data_dir,clear_memory,load_memory,hardware_info,diagnostics,release_vram,start_engine,stop_engine,export_logs,export_diagnostic_pack,network_audit,clear_network_audit,open_diagnostic_location,open_log_location,export_page_bundle,close_app]).build(tauri::generate_context!()).expect("build failed");app.run(|h,e|if matches!(e,tauri::RunEvent::Exit){shutdown(h.state::<AppState>().inner())});}
#[cfg(target_os="windows")] trait WinFlags{fn creation_flags(&mut self,f:u32)->&mut Self;}#[cfg(target_os="windows")] impl WinFlags for Command{fn creation_flags(&mut self,f:u32)->&mut Self{use std::os::windows::process::CommandExt;CommandExt::creation_flags(self,f)}}#[cfg(not(target_os="windows"))] trait WinFlags{fn creation_flags(&mut self,_:u32)->&mut Self;}#[cfg(not(target_os="windows"))] impl WinFlags for Command{fn creation_flags(&mut self,_:u32)->&mut Self{self}}
