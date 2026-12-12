"""Mux per-frame Gyroflow Protobuf JSONL into a new copy of a zero-origin MOV."""
import argparse
from fractions import Fraction
from itertools import pairwise
import json
import os
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from google.protobuf import descriptor_pb2, descriptor_pool, json_format, message_factory


def frame_messages(src, message):
    lines = (line for line in src if line.strip())
    first = json_format.Parse(next(lines, ""), message())
    if not first.HasField("header") or first.magic_string != "GyroflowProtobuf" or first.protocol_version != 1:
        raise ValueError("Expected a Gyroflow Protobuf v1 clip header")
    if not first.HasField("frame"):
        following = json_format.Parse(next(lines, ""), message())
        if following.HasField("header") or not following.HasField("frame"):
            raise ValueError("Expected the first frame after the clip header")
        if following.magic_string not in ("", first.magic_string) or following.protocol_version not in (0, 1):
            raise ValueError("Conflicting Gyroflow format in first frame")
        first.frame.CopyFrom(following.frame)
    yield first
    for row in lines:
        sample = json_format.Parse(row, message())
        if sample.magic_string not in ("", first.magic_string) or sample.protocol_version not in (0, 1):
            raise ValueError("Conflicting Gyroflow format in frame")
        if sample.HasField("header"):
            raise ValueError("Unexpected second clip header")
        sample.magic_string = first.magic_string
        sample.protocol_version = first.protocol_version
        yield sample


def embed(video: Path, telemetry: Path, schema: Path, output: Path) -> None:
    if output.exists():
        raise FileExistsError(output)
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames",
        "-show_entries", "stream=time_base,start_pts,duration_ts:frame=best_effort_timestamp",
        "-of", "json", str(video.resolve()),
    ]))
    movie = info["streams"][0]
    pts = [int(frame["best_effort_timestamp"]) for frame in info["frames"]]
    if not pts or pts[0] != 0 or int(movie["start_pts"]) != 0:
        raise ValueError("Expected a video timeline starting at zero")
    ticks = Fraction(movie["time_base"])
    pts.append(int(movie["duration_ts"]))
    if any(end <= start for start, end in pairwise(pts)):
        raise ValueError("Video timestamps must increase strictly")

    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp).resolve()
        descriptor = work / "schema.pb"
        subprocess.run(["protoc", "-I", str(schema.resolve().parent),
                        f"--descriptor_set_out={descriptor}", schema.name], check=True)
        definitions = descriptor_pb2.FileDescriptorSet.FromString(descriptor.read_bytes())
        pool = descriptor_pool.DescriptorPool()
        for item in definitions.file:
            pool.Add(item)
        main_type = pool.FindMessageTypeByName("Main")
        if hasattr(message_factory, "GetMessageClass"):
            message = message_factory.GetMessageClass(main_type)
        else:
            message = message_factory.MessageFactory(pool).GetPrototype(main_type)

        data = work / "frames.bin"
        stream = ET.Element("NHNTStream", version="1.0", timeScale=str(ticks.denominator),
                            mediaType="meta", mediaSubType="gyrf", baseMediaFile=data.name)
        with telemetry.open(encoding="utf-8-sig") as src, data.open("wb") as dst:
            samples = frame_messages(src, message)
            for index, ((start, end), sample) in enumerate(zip(pairwise(pts), samples, strict=True), 1):
                if sample.frame.frame_number != index:
                    raise ValueError(f"Expected frame number {index}")
                payload = sample.SerializeToString()
                ET.SubElement(stream, "NHNTSample", DTS=str(start * ticks.numerator),
                              duration=str((end - start) * ticks.numerator),
                              mediaOffset=str(dst.tell()), dataLength=str(len(payload)), isRAP="yes")
                dst.write(payload)
        description = work / "frames.nhml"
        ET.ElementTree(stream).write(description, encoding="utf-8", xml_declaration=True)
        result = work / "output.mov"
        subprocess.run(["MP4Box", "-add", description.name, str(video.resolve()), "-out", str(result)],
                       cwd=work, check=True)
        os.link(result, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "telemetry", "schema", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    embed(args.video, args.telemetry, args.schema, args.output)
