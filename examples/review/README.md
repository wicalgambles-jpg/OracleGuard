# A change to a dispatch service

Run the example from the OracleGuard checkout. Place the downloaded app at the top of the checkout or adjust its path.

```sh
python -I oracleguard.pyz review examples/review/after --base examples/review/before
```

The two copies of `desk.py` are identical. The change in [store.py](after/store.py) has two effects. At [line 5](after/desk.py#L5), the price calculation still accepts the call but moves `4` from `rate` to `extra`. At [line 6](after/desk.py#L6), a shipping lane is missing. Review the new parameter order, prefer a keyword-only addition and pass the intended lane explicitly.

The test in [checks.py](after/checks.py) still expects two jobs. The new queue must seal a parcel between packing and shipping. The report includes that legal schedule. A second test assumes a directory order. Sort the file names if order is irrelevant. The example intentionally returns 1. The [review guide](../../docs/review.md) explains how the decision changes under different policies.

These are static fixtures. The check does not open a directory named `uploads` or execute the service.
