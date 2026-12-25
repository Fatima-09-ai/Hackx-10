"""Start AquaGuard on this computer: python run.py, then open http://127.0.0.1:5000"""
from aquaguard import create_app

app = create_app()

if __name__ == "__main__":
    # Local only. Going online needs HTTPS, a production server and a security review.
    app.run(host="127.0.0.1", port=5000)
