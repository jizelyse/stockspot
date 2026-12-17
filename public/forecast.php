<?php
require __DIR__ . '/../includes/bootstrap.php';
require_login();

/** Ask the forecast service (a separate container) for its report. Returns [data|null, error|null]. */
function fetch_forecast(): array {
    if (FORECAST_URL === '') return [null, 'The forecast service is not configured (FORECAST_URL is empty).'];
    $ch = curl_init(rtrim(FORECAST_URL, '/') . '/forecast');
    curl_setopt_array($ch, [
        CURLOPT_RETURNTRANSFER => true, CURLOPT_CONNECTTIMEOUT => 3, CURLOPT_TIMEOUT => 12,
        CURLOPT_HTTPHEADER => ['X-Forecast-Token: ' . FORECAST_TOKEN, 'Accept: application/json'],
    ]);
    $body = curl_exec($ch); $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE); curl_close($ch);
    if ($body === false || $code !== 200) return [null, "The forecast service did not respond (HTTP $code). The rest of StockSpot still works."];
    $data = json_decode($body, true);
    return is_array($data) && isset($data['products']) ? [$data, null] : [null, 'The forecast service returned an unexpected response.'];
}

/** Inline SVG sparkline: solid = last 28 days sold, dashed = next 14 days forecast. */
function sparkline(array $hist, array $fc): string {
    $all = array_merge($hist, $fc); $n = count($all);
    if ($n < 2) return '';
    $w = 150; $h = 34; $max = max(1.0, max($all));
    $pt = function (int $i, float $v) use ($w, $h, $max, $n) { return round($i * ($w - 2) / ($n - 1) + 1, 1) . ',' . round($h - 2 - $v / $max * ($h - 4), 1); };
    $a = []; foreach ($hist as $i => $v) $a[] = $pt($i, (float)$v);
    $b = []; $off = count($hist) - 1;
    foreach (array_merge([end($hist)], $fc) as $j => $v) $b[] = $pt($off + $j, (float)$v);
    return '<svg class="spark" viewBox="0 0 ' . $w . ' ' . $h . '" width="' . $w . '" height="' . $h . '" role="img" aria-label="Sales last 28 days and forecast next 14 days">'
        . '<polyline fill="none" stroke="#b0316b" stroke-width="1.6" points="' . implode(' ', $a) . '"/>'
        . '<polyline fill="none" stroke="#d6457f" stroke-width="1.6" stroke-dasharray="3 3" points="' . implode(' ', $b) . '"/></svg>';
}
function forecast_badge(string $s): string {
    $cls = ['OUT' => 'bad', 'REORDER NOW' => 'bad', 'ORDER SOON' => 'warn', 'OK' => 'ok'][$s] ?? 'info';
    return '<span class="badge ' . $cls . '">' . e($s) . '</span>';
}

[$data, $error] = fetch_forecast();
page_header('Forecast & reorder', 'forecast');

if ($error): ?>
<div class="alert error"><?= e($error) ?></div>
<?php else:
    $s = $data['summary']; $set = $data['settings'];
    $pct = fn($v) => $v === null ? '-' : round($v * 100) . '%';
?>
<p class="hint">Estimated from your recorded sales (Stock Out entries) up to yesterday. Assumes orders arrive in <?= (int)$set['lead_time_days'] ?> days and are placed every <?= (int)$set['review_days'] ?> days. Data as of <?= e($data['as_of']) ?>.</p>
<div class="cards">
  <div class="card bad"><div class="n"><?= (int)$s['reorder_now'] ?></div><div class="l">Reorder now (will run out before a new order arrives)</div></div>
  <div class="card warn"><div class="n"><?= (int)$s['order_soon'] ?></div><div class="l">Order soon</div></div>
  <div class="card warn"><div class="n"><?= (int)$s['expiry_risk_units'] ?></div><div class="l">Units likely to expire unsold (<?= e(money($s['expiry_risk_cost'])) ?> at cost)</div></div>
  <div class="card"><div class="n"><?= e($pct($s['holdout_wape_model'])) ?></div><div class="l">Daily forecast error on the last 4 weeks, vs <?= e($pct($s['holdout_wape_baseline'])) ?> for "same as last week"</div></div>
</div>
<div class="tablewrap"><table>
<tr><th>Product</th><th>Status</th><th class="num">On hand</th><th class="num">Avg / day</th><th class="num">Days of cover</th><th class="num">Suggested order</th><th>May expire unsold</th><th>Last 28 days &amp; next 14</th><th>Model</th></tr>
<?php foreach ($data['products'] as $p): $r = $p['expiry_risk']; $bt = $p['backtest']; ?>
<tr>
  <td><a href="product_view.php?id=<?= (int)$p['product_id'] ?>"><?= e($p['name']) ?></a><br><small class="hint"><?= e($p['sku']) ?></small></td>
  <td><?= forecast_badge($p['status']) ?></td>
  <td class="num"><?= (int)$p['on_hand'] ?><?php if ($p['expired_units'] > 0): ?><br><small class="hint"><?= (int)$p['expired_units'] ?> expired</small><?php endif; ?></td>
  <td class="num"><?= e(number_format((float)$p['avg_daily'], 1)) ?></td>
  <td class="num"><?= $p['days_of_cover'] === null ? '60+' : e(number_format((float)$p['days_of_cover'], 1)) ?></td>
  <td class="num"><?= $p['suggested_order'] > 0 ? '<b>' . (int)$p['suggested_order'] . '</b> ' . e($p['unit']) : '-' ?></td>
  <td><?php if ($r['units'] > 0): ?><span class="badge warn"><?= (int)$r['units'] ?> units</span> <small class="hint"><?= e(money($r['cost'])) ?> by <?= e($r['first_expiry']) ?></small><?php else: ?>-<?php endif; ?></td>
  <td><?= sparkline($p['history'], $p['forecast']) ?></td>
  <td><small><?= e($p['model_label']) ?></small><br><small class="hint"><?php
      if ($bt) echo $bt['skill'] >= 0 ? e($pct($bt['skill'])) . ' less error than baseline' : e($pct(-$bt['skill'])) . ' more error than baseline';
      else echo e($p['note'] ?: 'Not enough history to test'); ?></small></td>
</tr>
<?php endforeach; ?>
</table></div>
<div class="panel" style="margin-top:16px">
<h2 style="margin-top:0">How to read this</h2>
<ul>
<li><b>Model</b> is chosen per product by testing candidates on past weeks. The error shown is measured on the most recent 4 weeks, which were not used for choosing. <?= (int)$s['beats_baseline'] ?> of <?= (int)$s['backtested_products'] ?> products are forecast better than "same as last week".</li>
<li><b>Suggested order</b> covers demand until the next delivery plus one review period, plus a safety buffer sized from the model's recent errors.</li>
<li><b>May expire unsold</b> sells stock first-expiry-first-out at the forecast rate and counts what is left on the expiry date.</li>
<li>These are estimates. Days when an item was out of stock record zero sales, which can make demand look lower than it was. Promotions and holidays are not modelled.</li>
</ul></div>
<?php endif; page_footer();
