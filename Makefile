.PHONY: venv run-light run-full validate-latest docker-build docker-run

venv:
	python -m venv .venv && . .venv/bin/activate && pip install -U pip -r requirements.txt

run-light:
	. .venv/bin/activate && python -m src.dp_orchestrator --profile light --out data/out/ca_projects_light.xlsx

run-full:
	. .venv/bin/activate && python -m src.dp_orchestrator --profile full --out data/out/ca_projects.xlsx

validate-latest:
	. .venv/bin/activate && python - <<'PY'
from src.validators import validate_rows
import pandas as pd
p='data/out/ca_projects.xlsx'
df=pd.read_excel(p)
ok,errs=validate_rows(df.to_dict('records'))
print('OK' if ok else f'FAIL: {len(errs)} errors')
PY

docker-build:
	docker build -t taiyo-ca:latest -f ops/Dockerfile .

docker-run:
	docker run --rm -v $(PWD)/data:/app/data taiyo-ca:latest
