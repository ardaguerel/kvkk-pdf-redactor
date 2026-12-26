# Text reader

Two small neural networks that find and read lines of writing, also handwriting. They run on your computer, without a connection.

| File | What it is | Source | SHA-256 |
|---|---|---|---|
| `find.onnx` | PP-OCRv6 small, finds lines | [PaddlePaddle/PP-OCRv6_small_det_onnx](https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det_onnx), commit 28fe589 | `d73e0058b7a8086bbd57f3d10b8bcd4ff95363f67e06e2762b5e814fe9c9410e` |
| `read.onnx` | PP-OCRv5 mobile, reads Latin letters | [PaddlePaddle/latin_PP-OCRv5_mobile_rec_onnx](https://huggingface.co/PaddlePaddle/latin_PP-OCRv5_mobile_rec_onnx), commit 89d3a50 | `7888113072263cb471b93f66dd5e2ad70548dc526fa1ace760d0d973dd121498` |
| `letters.txt` | The letters the second network knows, taken from its settings file | the same | |

Downloaded on 26 December 2026, unchanged. Made by the [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) authors, licence [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0).
