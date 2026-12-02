FROM python:3.13-slim-trixie
COPY requirements.txt .
RUN pip install -r requirements.txt
WORKDIR /app
COPY main.py /app
CMD ["python3", "main.py"]
