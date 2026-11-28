# Sustainable Intensification Tracker updates

The [public tracker](https://breakthroughinstitute.github.io/sustainable-intensification-tracker/) serves the [Breakthrough article](https://thebreakthrough.org/issues/food-agriculture-environment/sustainable-intensification-tracker). GitHub Actions checks the sources on Tuesdays at 14:23 UTC and publishes to the existing tracker URL. The `gh-pages` branch holds the public assets and latest validated data snapshot. The workflow and refresh script live on `main`.

## Refresh coverage

| Source | What updates |
| --- | --- |
| [USDA ERS productivity accounts](https://ers.usda.gov/data-products/agricultural-productivity-in-the-united-states) | U.S. farm output, inputs, total factor productivity and land input. The Overview, the Water intensity denominator, and the R&D smoothed and decade views use the same release. The published ERS economic-period bar chart uses the periods and rates from its cited release. |
| [USDA NASS Crop Production](https://esmis.nal.usda.gov/publication/crop-production) | Planted acres and harvested hectares per metric ton for corn, soybeans, wheat and cotton, with the same figures and source links in the CSV. Planting estimates can appear during the crop year. Yield-based measures start with the annual summary and take later revisions from the monthly reports. |
| [USDA ERS seed adoption](https://ers.usda.gov/data-products/adoption-of-genetically-engineered-crops-in-the-united-states) | U.S. share of corn, soybean and upland cotton acreage planted with genetically engineered varieties. The [NASS June Acreage report](https://esmis.nal.usda.gov/publication/acreage) supplies the newest year when it leads the ERS workbook. |
| [FAOSTAT Cropland Nutrient Balance](https://www.fao.org/faostat/en/#data/ESB) | U.S. cropland nitrogen surplus per hectare and nitrogen-use efficiency. |
| [NOAA Gulf hypoxia survey](https://oceanservice.noaa.gov/hazards/hypoxia/) | Surveyed area and the rolling mean of the five most recent completed surveys. |

The remaining indicators use editorially curated releases, including the greenhouse gas inventory, national water withdrawal totals, biotech reviews, public R&D expenditures, and studies by product. Some are historical studies with a fixed period. The charts show their observation years. The automated checks record source URLs and coverage in `data.json`. A failed source check leaves the last validated site live and marks the run failed on the [Actions page](https://github.com/breakthroughinstitute/sustainable-intensification-tracker/actions/workflows/tracker-pages.yml).

For a manual source check, run the workflow with **Publish validated data** cleared. To release changes already on `gh-pages`, run **Refresh and publish tracker** with **Check upstream agencies** cleared. To validate a local build, install `openpyxl==3.1.5` and run `python3 refresh_tracker_data.py /path/to/dist`. The separate Netlify review copy uses its own deployment.

## Breakthrough website embed

The embed shows a compact topic selector, a visible new-tab link on desktop, and an expandable explanation. The standalone and full-screen views use the wider layout. Keep the current GitHub Pages URL. To make the article scroll continuously through every chart, add `data-bti-tracker` to the iframe and load the resize script once through the Breakthrough website’s own JavaScript bundle.

```html
<iframe data-bti-tracker
  src="https://breakthroughinstitute.github.io/sustainable-intensification-tracker/?embed=1"
  title="U.S. Sustainable Intensification Tracker"
  allow="fullscreen" allowfullscreen loading="lazy"
  style="display:block;width:100%;height:800px;border:0;scroll-margin-top:80px">
</iframe>
<script src="/assets/embed-loader.js" defer></script>
```

Copy [the resize script](https://breakthroughinstitute.github.io/sustainable-intensification-tracker/embed-loader.js) to the website's assets and use its actual path. If the template gives embeds a video aspect ratio or a fixed-height wrapper, let the wrapper grow with the iframe. The script checks the window and origin, then updates the iframe height on load, topic changes and disclosure changes. Full-screen permissions and the height of the sticky article header are controlled by the host. Where the site permits only an iframe, use an explicit height, allow it to scroll, and keep the new-tab link accessible.

## Candidate additions

1. **High Plains groundwater and irrigation by basin.** Start under Water with the USGS High Plains water-level change map, then add a separate watershed view for modeled consumptive irrigation use in 2000–2020. The local declines make the limits of a national average concrete. Use an aquifer or watershed boundary and distinguish measurements, modeled consumptive use and withdrawals. [USGS High Plains map data](https://www.usgs.gov/data/data-maps-water-level-changes-high-plains-aquifer-parts-colorado-kansas-nebraska-new-mexico), [USGS irrigation reanalysis](https://www.usgs.gov/data/irrigation-water-use-reanalysis-2000-20-period-huc12-month-and-year-conterminous-united-states).
2. **Mississippi and Atchafalaya nutrient loads.** Add USGS flow-normalized nitrogen and phosphorus delivery through 2025 beside the Gulf survey. The chart would connect field-level nutrient balances to what reaches the Gulf and help explain why the annual dead zone can vary with river flow and weather. [USGS nutrient-load data](https://doi.org/10.5066/P1BCA8QV).
3. **State and county crop yields and acreage.** Start with corn and soybeans in Quick Stats, preserving suppressed or unavailable estimates as gaps. Use crop yield and harvested acres together, or integrate five-year Census of Agriculture figures for practice adoption. ERS state-level total factor productivity ends in 2015 and belongs in a historical view. [USDA NASS Quick Stats](https://www.nass.usda.gov/Quick_Stats/), [USDA ERS productivity accounts](https://ers.usda.gov/data-products/agricultural-productivity-in-the-united-states).
4. **Gridded crop cover and crop rotations.** USDA’s Cropland Data Layer can show where cropland shifts or crops change. Use a consistent 30-meter product for time comparisons, check the 2024 resolution and classifier change, and show crop cover as a satellite classification. [USDA Cropland Data Layer releases](https://www.nass.usda.gov/Research_and_Science/Cropland/Release/index.php).
