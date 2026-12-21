# SlabBid weather data

Storm totals forecast files for the SlabBid apps (SlabBid Mixer, SlabBid Pro): snow, rain, freezing rain, highest wind
gust and lowest temperature for the lower 48, from four forecasts. Each forecast is kept as its own numbers. The NOAA
National Blend of Models is NOAA's own blend, read as NOAA publishes it (its own snowfall, precipitation, ice
accretion, gusts and temperature); these files do not blend or average anything themselves.

The files are published as releases by `.github/workflows/build.yml` (see `scripts/build.py` for the format).

## Data credits
- ECMWF open data, Creative Commons Attribution 4.0 (https://www.ecmwf.int/en/forecasts/datasets/open-data)
- NOAA Global Forecast System (GFS), a work of the US government, public domain
- Environment and Climate Change Canada, Global Deterministic Prediction System (GDPS). Contains information licensed
  under the Open Government Licence – Canada.
- NOAA National Blend of Models (NBM), a work of the US government, public domain

These are computer forecasts, not warnings. Only the National Weather Service issues warnings in the United States.
