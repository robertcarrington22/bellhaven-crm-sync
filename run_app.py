"""Start the review app from any folder: python run_app.py"""
from bellhaven.app import app
from bellhaven import config

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=config.REVIEW_PORT, debug=False)
