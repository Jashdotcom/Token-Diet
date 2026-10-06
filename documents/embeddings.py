from sentence_transformers import SentenceTransformer

MODEL_NAME = "all-MiniLM-L6-v2"

model = SentenceTransformer(MODEL_NAME)

def generate_embedding(text):
    embedding = model.encode(text)
    return embedding.tolist()

python_1 = generate_embedding("Python is a programming language")
python_2 = generate_embedding("Python is commonly used for software development.")
car = generate_embedding("Cars have four wheels and an engine.")