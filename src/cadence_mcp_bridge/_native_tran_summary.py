"""Opt-in Python 2.6 native transient summary. Imported by host, appended to rendering.py."""

# mypy: ignore-errors
# ruff: noqa: UP031 -- Python 2.6 installation
import math
import re


def summary_reader(job, source, header, nodes, limit, preamble):
    if (
        not 1 <= len(nodes) <= 3
        or not 4097 <= limit <= 65536
        or any(not re.match(r"^[a-z][a-z0-9-]{0,63}$", n["logical_id"]) for n in nodes)
    ):
        raise ValueError("summary_signal_inventory")
    names = " ".join('"' + n["selector"] + '"' for n in nodes)
    ids = " ".join('"' + n["logical_id"] + '"' for n in nodes)
    return (
        preamble
        + """
let((port wave axes series vec n x y t0 t1 d v0 v1 lo hi first area dtlo dthi)
  port=outfile("%s/generic-frame.txt") unless(port exit(1))
  unless(openResults("%s/psf") && selectResult('tran) close(port) exit(1))
  foreach(name list(%s)
    wave=mcpGenericData(name substring(name 2))
    unless(wave && drIsWaveform(wave) close(port) exit(1))
    x=drGetWaveformXVec(wave) y=drGetWaveformYVec(wave)
    unless(drVectorLength(x)==drVectorLength(y) && (!n || n==drVectorLength(x)) close(port) exit(1))
    n=drVectorLength(x) axes=cons(x axes) series=cons(y series))
  unless(n>=2 && n<=%d close(port) exit(1))
  axes=reverse(axes) series=reverse(series)
  fprintf(port "%s\\n")
  foreach(name list(%s)
    vec=car(series) series=cdr(series)
    area=0.0 dtlo=nil dthi=nil
    for(i 0 sub1(n)
      t1=drGetElem(car(axes) i)
      foreach(axis axes unless(t1==drGetElem(axis i) close(port) exit(1)))
      v1=drGetElem(vec i)
      unless(numberp(v1) && imag(v1)==0 close(port) exit(1))
      v1=real(v1)
      if(i==0 then
        first=v1 lo=v1 hi=v1
      else
        d=t1-t0 unless(d>0 close(port) exit(1))
        dtlo=if(dtlo then min(dtlo d) else d) dthi=if(dthi then max(dthi d) else d)
        area=area+d*(v0/2.0+v1/2.0) lo=min(lo v1) hi=max(hi v1))
      t0=t1 v0=v1)
    fprintf(port "S|%%s|%%d|%%.17g|%%.17g|%%.17g|%%.17g|%%.17g|%%.17g|%%.17g|%%.17g|%%.17g\\n"
     name n drGetElem(car(axes) 0) t1 dtlo dthi lo hi first v1 area/(t1-drGetElem(car(axes) 0))))
  fprintf(port "END\\n") close(port) exit(0))
"""
        % (job, source, names, limit, header, ids)
    ).encode("ascii")


def summary_frame(data, header, inputs, registration):
    if (
        registration.get("schema_version") != 4
        or inputs.get("analysis") != "tran"
        or registration["sources"]
        or registration["transfer"] is not None
        or not 4097 <= registration["maximum_samples"] <= 65536
        or not 1 <= len(registration["nodes"]) <= 3
        or len(data) > 4096
    ):
        raise ValueError("summary_frame_scope")
    lines = data.decode("ascii").splitlines()
    if (
        not data.endswith(b"\n")
        or len(lines) != len(registration["nodes"]) + 2
        or lines[0] != header
        or lines[-1] != "END"
    ):
        raise ValueError("summary_frame_identity")
    output = []
    sample_grid = None
    for i, node in enumerate(registration["nodes"]):
        line = lines[i + 1]
        cells = line.split("|")
        if (
            len(cells) != 12
            or cells[:2] != ["S", node["logical_id"]]
            or not re.match(r"^[1-9][0-9]{0,4}$", cells[2])
            or any(
                len(v) > 48
                or not re.match(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$", v)
                for v in cells[3:]
            )
        ):
            raise ValueError("summary_frame_inventory")
        n = int(cells[2])
        values = [float(s) for s in cells[3:]]
        if any(math.isnan(v) or math.isinf(v) for v in values):
            raise ValueError("summary_number")
        start, end, dtlo, dthi, lo, hi, first, last, mean = values
        stop = float(inputs["stop_s"])
        step = float(inputs["maxstep_s"])
        grid = (n, start, end, dtlo, dthi)
        tolerance = max(abs(lo), abs(hi), 1.0) * 1e-12
        if (
            not 2 <= n <= registration["maximum_samples"]
            or start != 0
            or abs(end - stop) > stop * 1e-9
            or not 0 < dtlo <= dthi <= step * (1 + 1e-8)
            or lo > hi
            or not lo <= first <= hi
            or not lo <= last <= hi
            or not lo - tolerance <= mean <= hi + tolerance
            or not dtlo * (n - 1) * (1 - 1e-8) <= end <= dthi * (n - 1) * (1 + 1e-8)
            or (sample_grid is not None and sample_grid != grid)
        ):
            raise ValueError("summary_original_grid_or_range")
        sample_grid = grid
        output.append(
            dict(
                logical_id=node["logical_id"],
                unit="V",
                minimum=lo,
                maximum=hi,
                first=first,
                last=last,
                time_weighted_mean=mean,
                sample_count=n,
                start_s=start,
                stop_s=end,
                minimum_step_s=dtlo,
                maximum_step_s=dthi,
            )
        )
    return output
