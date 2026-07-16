import uvicorn


def main() -> None:
    uvicorn.run("opampserver.app:app", host="0.0.0.0", port=4320, reload=False)


if __name__ == "__main__":
    main()
