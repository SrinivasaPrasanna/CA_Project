import os, pandas as pd, datetime, shutil

def publish_rows(rows, out_dir: str, filename: str):
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    dated_dir = os.path.join(out_dir, stamp)
    os.makedirs(dated_dir, exist_ok=True)
    out_path = os.path.join(dated_dir, filename)
    import pandas as pd
    df = pd.DataFrame(rows)
    if out_path.endswith(".csv"):
        df.to_csv(out_path, index=False, encoding="utf-8")
    else:
        df.to_excel(out_path, index=False)

    latest_dir = os.path.join(out_dir, "latest")
    os.makedirs(latest_dir, exist_ok=True)
    latest_path = os.path.join(latest_dir, filename)
    try:
        if os.path.exists(latest_path):
            os.remove(latest_path)
        shutil.copyfile(out_path, latest_path)
    except Exception:
        pass
    return out_path, latest_path
