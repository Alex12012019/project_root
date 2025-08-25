FROM docker.io/nvidia/cuda:12.4.1-runtime-ubuntu22.04
RUN apt-get update && apt-get install -y \
    python3 python3-pip build-essential wget git \
    && apt-get clean
WORKDIR /app
RUN pip3 install --upgrade pip
RUN pip3 install requests beautifulsoup4 lxml pandas playwright
RUN playwright install chromium
COPY pipeline.py .
CMD ["python3", "/app/pipeline.py"]