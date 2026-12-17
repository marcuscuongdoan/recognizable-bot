FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
COPY scraper.py uploader.py main.py ask.py ./
ENTRYPOINT ["python"]
CMD ["main.py"]
