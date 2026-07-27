import platform
import subprocess
import json
import psutil

def get_cmd_output(cmd):
    try:
        return subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.STDOUT).strip()
    except subprocess.CalledProcessError:
        return "Not available"

def collect_sysinfo():
    sysinfo = {
        "OS": platform.system() + " " + platform.release() + " (" + platform.version() + ")",
        "CPU": platform.processor(),
        "Core_Count": psutil.cpu_count(logical=False),
        "Logical_Cores": psutil.cpu_count(logical=True),
        "RAM_GB": round(psutil.virtual_memory().total / (1024**3), 2),
        "Python_Version": platform.python_version(),
        "Go_Version": get_cmd_output("go version").split(" ")[2] if "go version" in get_cmd_output("go version") else "Not found",
        "Docker_Version": get_cmd_output("docker --version"),
        "CUDA_Version": get_cmd_output("nvcc --version | grep release | awk '{print $5}'") if "release" in get_cmd_output("nvcc --version") else "Not available/CPU mode",
    }
    
    # Attempt to get GPU if nvidia-smi exists
    gpu_info = get_cmd_output("nvidia-smi --query-gpu=name,memory.total --format=csv,noheader")
    if gpu_info != "Not available" and not gpu_info.startswith("'nvidia-smi' is not recognized") and not gpu_info.startswith("nvidia-smi: command not found"):
        sysinfo["GPU"] = gpu_info
    else:
        sysinfo["GPU"] = "No discrete NVIDIA GPU detected"

    print(json.dumps(sysinfo, indent=4))
    
    with open("sysinfo.json", "w") as f:
        json.dump(sysinfo, f, indent=4)

if __name__ == "__main__":
    collect_sysinfo()
