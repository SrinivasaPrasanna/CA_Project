FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install -U pip && pip install -r requirements.txt
COPY . /app
ENV PYTHONUNBUFFERED=1
CMD ["python","-m","src.dp_orchestrator","--profile","full","--out","data/out/ca_projects.xlsx"]
