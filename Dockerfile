FROM python:3.12-slim

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /home/user/app
COPY --chown=user:user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user:user src ./src
COPY --chown=user:user main.py .env.example ./

ENV HOST=0.0.0.0
ENV PORT=7860
EXPOSE 7860

CMD ["sh", "-c", "python main.py serve --host 0.0.0.0 --port ${PORT:-7860}"]
