# Projects (fictional test persona)

## MedInsight AI
A retrieval-augmented assistant for summarising patient discharge notes. Used BM25 plus dense retrieval with reciprocal rank fusion over 12,000 de-identified notes. Evaluated with 200 clinician-written questions and reached 0.86 recall at five. Built with LangChain-free Python, pgvector and a 7B instruction model served through vLLM.

## IPL Dashboard
A Streamlit dashboard that visualises ball-by-ball cricket data from 15 IPL seasons. Added a win-probability model trained with gradient boosting that reached 0.78 AUC on held-out seasons. The hardest part was cleaning inconsistent player names across seasons.

## SnakeByte
A terminal Snake game written in Rust to learn ownership and borrowing. Implemented a fixed-timestep game loop and a high-score file. About 600 lines of code.

## Smart Home Controller
An MQTT-based controller for lights and fans using an ESP32 and a Raspberry Pi. Wrote the Python service that schedules devices and exposes a small REST API. Power usage dropped about 15 percent in a two-month trial at home.

## Weaknesses and growth
I sometimes over-engineer early prototypes; I now time-box spikes to two days and write down what I will not build. I am improving my public speaking by presenting at the university ML reading group every month.
