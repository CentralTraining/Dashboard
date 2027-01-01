async function syncCenterShopCatalog({ tools, mode = 'nightly', apply = false }) {
  const project_id = 'qruxqlsbhyhwiqjdkyyc';
  const sourceTitle = 'DS GÁN SHOP PGS';
  const targetTitle = 'Ds GÁN SHOP TRAINER - SALE';
  const targetHeader = ['Store ID', 'Store name', 'Store address', 'Area', 'Vùng',
    'Province', 'District', 'Channel', 'Type', 'Trainer', 'Sale'];
  const areas = { danang: 'ĐÀ NẴNG', hue: 'HUẾ', nhatrang: 'NHA TRANG',
    binhdinh: 'BÌNH ĐỊNH', taynguyen: 'TÂY NGUYÊN', vungtau: 'VŨNG TÀU' };
  const clean = value => String(value ?? '').trim().replace(/\s+/g, ' ');
  const norm = value => clean(value).normalize('NFD').toLowerCase()
    .replace(/đ/g, 'd').replace(/[^a-z0-9]/g, '');
  const shopId = value => clean(value).replace(/^'+/, '').replace(/\.0+$/, '').toUpperCase();
  const area = value => areas[norm(value)] || '';
  const shopNameKey = (name, shopArea) => norm(name) + ':' + norm(shopArea);
  const safeValue = value => clean(value).replace(/^(?:#N\/A|N\/A|NULL|NONE|[-—])$/i, '');
  const identifier = value => /^[A-Z0-9][A-Z0-9_-]{0,39}$/.test(value) && !['0', 'NA', 'NULL'].includes(value);
  const literal = value => "'" + String(value).replaceAll("'", "''") + "'";
  const data = result => {
    const value = result.structuredContent ?? JSON.parse(result.content[0].text);
    if (result.isError || value.error || value.error_code) throw Error('Connector returned an error.');
    return value;
  };
  const query = async query => {
    const response = data(await tools.mcp__codex_apps__supabase_execute_sql({ project_id, query }));
    const body = response.result.match(/<untrusted-data-[^>\n]+>\n([\s\S]+?)\n<\/untrusted-data-/);
    if (!body) throw Error('Dashboard database did not return a verifiable result.');
    return JSON.parse(body[1]);
  };
  if (mode !== 'nightly' && mode !== 'latest') throw Error('Invalid reconciliation mode.');
  const runDate = "(now() at time zone 'Asia/Saigon')::date";
  const runFilter = mode === 'latest' ? `r.day = ${runDate}` : `r.day = ${runDate} - 1`;
  const candidateSQL = `
    with latest as (
      select r.id, r.day, r.status, r.summary, s.spreadsheet_id
      from center_hr_private.test_runs r join center_hr_private.test_sources s
        on s.month=r.month and s.version=r.source_version
      where ${runFilter} and r.kind in ('manual','cron')
      order by r.started_at desc, r.id desc limit 1
    )
    select r.id as run_id, r.day, r.spreadsheet_id as source_id,
      substring(k.value->>'url' from '/spreadsheets/d/([A-Za-z0-9_-]+)') as target_id,
      substring(k.value->>'url' from '[#?&]gid=([0-9]+)') as target_gid
    from latest r cross join public.kv_store k
    where r.status='succeeded' and r.summary->>'sheetVerified'='true'
      and r.summary->>'extraSheetVerified'='true' and r.summary->>'dataImported'='true'
      and k.key='gsync_config:shopTrainerSheetBtn'`;
  const [run] = await query(candidateSQL);
  if (!run) return { state: 'waiting_for_verified_hr' };

  async function metadata(spreadsheet_id, title) {
    const result = data(await tools.mcp__codex_apps__google_drive_get_spreadsheet_metadata({
      spreadsheet_id, charts_only: true
    }));
    const matches = result.sheets.map(sheet => sheet.properties).filter(p => p.title === title);
    if (matches.length !== 1) throw Error('Expected one configured shop tab.');
    if (matches[0].gridProperties.rowCount > 20000) throw Error('Shop sheet exceeds the supported row count.');
    return matches[0];
  }
  async function ranges(spreadsheet_id, sheet_name, coordinates, option) {
    const response = data(await tools.mcp__codex_apps__google_drive_get_spreadsheet_ranges({
      spreadsheet_id, ranges: coordinates.map(range => ({ sheet_name, range })),
      value_render_option: option || 'FORMATTED_VALUE'
    }));
    if (response.valueRanges.length !== coordinates.length) throw Error('Incomplete shop rows.');
    return { stamp: response.modified_time, values: response.valueRanges.map(r => r.values || []) };
  }
  const [sourceSheet, targetSheet, aliases] = await Promise.all([
    metadata(run.source_id, sourceTitle), metadata(run.target_id, targetTitle),
    query(`select a.key as alias, a.value->>'shopId' as id, a.value->>'shopName' as name, a.value->>'area' as area
      from public.kv_store k cross join lateral jsonb_each(k.value) a where k.key='shopCatalogAliases'`)
  ]);
  if (String(targetSheet.sheetId) !== run.target_gid || sourceSheet.gridProperties.columnCount < 15 ||
      targetSheet.gridProperties.columnCount < targetHeader.length) throw Error('Shop sheet configuration changed.');
  const header = (await ranges(run.source_id, sourceTitle, ['A1:O1'])).values[0][0];
  const sourceHeaders = { 1: 'Staff Name', 5: 'Area', 6: 'Province', 7: 'District',
    8: 'Shop ID', 9: 'Shop', 10: 'Channel', 14: 'Loại gán shop' };
  if (Object.entries(sourceHeaders).some(([i, name]) => norm(header?.[i]) !== norm(name))) {
    throw Error('Assignment export columns changed.');
  }

  async function readTarget(gridRows) {
    const chunks = [];
    for (let first = 1; first <= gridRows; first += 750) {
      chunks.push(`A${first}:K${Math.min(first + 749, gridRows)}`);
    }
    const result = await ranges(run.target_id, targetTitle, chunks);
    if (targetHeader.some((name, i) => norm(result.values[0][0]?.[i]) !== norm(name))) {
      throw Error('Shop mapping columns changed.');
    }
    const rows = result.values.flatMap((part, i) => part.map((cells, j) => ({
      row: i * 750 + j + 1, cells
    }))).filter(entry => entry.row !== 1 && entry.cells.some(safeValue));
    return { rows, stamp: result.stamp, last: rows.at(-1)?.row || 1 };
  }
  const sourceCalls = [];
  for (let start = 2; start <= sourceSheet.gridProperties.rowCount; start += 700) {
    const end = Math.min(start + 699, sourceSheet.gridProperties.rowCount);
    sourceCalls.push(ranges(run.source_id, sourceTitle, [`B${start}:B${end}`, `F${start}:K${end}`, `O${start}:O${end}`]));
  }
  const [batches, target] = await Promise.all([
    Promise.all(sourceCalls), readTarget(targetSheet.gridProperties.rowCount)
  ]);
  const sourceStamps = new Set(batches.map(b => b.stamp));
  if (sourceStamps.size !== 1 || !batches[0]?.stamp || !target.stamp) throw Error('Shop sheets changed while being read.');

  const source = new Map();
  for (const { values: [people, shops, roles] } of batches) {
    shops.forEach(([rawArea, province, district, rawId, name, channel], i) => {
      const id = shopId(rawId), shopArea = area(rawArea);
      if (!identifier(id) || !shopArea || !safeValue(name)) return;
      const entries = source.get(id) || [];
      entries.push({ shopArea, province: safeValue(province), district: safeValue(district),
        name: safeValue(name), channel: safeValue(channel),
        role: norm(roles[i]?.[0]), person: safeValue(people[i]?.[0]) });
      source.set(id, entries);
    });
  }
  if (!source.size || !target.rows.length) throw Error('Empty shop source or catalog.');
  const targetIds = new Set(target.rows.map(entry => shopId(entry.cells[0])));
  const targetNames = new Set(target.rows.map(({ cells }) => shopNameKey(cells[1], cells[3])));
  let resolvedAliases = 0;
  for (const mapping of aliases) {
    const alternate = shopId(mapping.alias), primary = shopId(mapping.id);
    const alternateRows = source.get(alternate);
    if (!alternateRows || !identifier(primary) || primary === alternate) continue;
    const identity = shopNameKey(mapping.name, mapping.area);
    const matches = row => shopNameKey(row.name, row.shopArea) === identity;
    if (targetIds.has(alternate)) throw Error('A verified alternate shop code is present as a catalog row.');
    const sourcePrimary = source.get(primary) || [];
    const targetPrimary = target.rows.filter(({ cells }) => shopId(cells[0]) === primary);
    if (!norm(mapping.name) || !area(mapping.area) || !alternateRows.every(matches) ||
        !sourcePrimary.every(matches) || targetPrimary.length > 1 ||
        targetPrimary.some(({ cells }) => shopNameKey(cells[1], cells[3]) !== identity) ||
        (!sourcePrimary.length && !targetPrimary.length)) continue;
    source.set(primary, [...sourcePrimary, ...alternateRows]);
    source.delete(alternate);
    resolvedAliases++;
  }
  const nameShopIds = new Map();
  for (const [id, entries] of source) {
    for (const row of entries) {
      const key = shopNameKey(row.name, row.shopArea);
      if (!nameShopIds.has(key)) nameShopIds.set(key, new Set());
      nameShopIds.get(key).add(id);
    }
  }
  function unique(values, key = norm) {
    const map = new Map(values.filter(Boolean).map(value => [key(value), value]));
    return map.size === 1 ? map.values().next().value : '';
  }
  const add = [];
  let conflicts = 0;
  for (const [id, entries] of source) {
    if (targetIds.has(id)) continue;
    const name = unique(entries.map(r => r.name)), shopArea = unique(entries.map(r => r.shopArea));
    const channel = unique(entries.map(r => r.channel));
    const key = shopNameKey(name, shopArea);
    if (!name || !shopArea || !channel || targetNames.has(key) || nameShopIds.get(key)?.size !== 1) {
      conflicts++;
      continue;
    }
    const trainer = unique(entries.filter(r => r.role === 'trainer').map(r => r.person));
    const sale = unique(entries.filter(r => ['sale','sales'].includes(r.role)).map(r => r.person));
    add.push([id, name, '', shopArea, 'MIEN TRUNG', unique(entries.map(r => r.province)),
      unique(entries.map(r => r.district)), channel, '', trainer, sale]);
  }
  add.sort((a, b) => a[0].localeCompare(b[0], 'en', { numeric: true }));
  const numericId = id => /^([1-9]\d{0,13})$/.test(id);
  const report = { sourceShops: source.size, currentSheetRows: target.rows.length,
    toAppend: add.length, conflicts, resolvedAliases, includes36997: add.some(row => row[0] === '36997') };
  if (!apply) return { state: 'preview', ...report };

  async function checkReceipt() {
    const [fresh] = await query(candidateSQL);
    if (JSON.stringify(fresh) !== JSON.stringify(run)) throw Error('A newer HR receipt or target configuration superseded this run.');
  }
  function channelGroup(channel) {
    const key = norm(channel);
    if (/^(tgdd|dmx|mwg|tgdddmx|dmxtgdd)$/.test(key) || /thegioididong|dienmayxanh/.test(key)) return 'MWG';
    if (/^(fpt|viettel|cellphones?|cps)$/.test(key) || /cholon|hoangha|cellphone/.test(key)) return 'K.A';
    return 'IND';
  }
  let current = target;
  let gridRows = targetSheet.gridProperties.rowCount;
  for (let start = 0; start < add.length; start += 300) {
    const batch = add.slice(start, start + 300);
    const [sourceNow, targetNow] = await Promise.all([
      ranges(run.source_id, sourceTitle, ['I1:J1']),
      ranges(run.target_id, targetTitle, ['A1:B1'])
    ]);
    if ((run.source_id !== run.target_id && sourceNow.stamp !== batches[0].stamp) ||
        targetNow.stamp !== current.stamp) throw Error('Shop sheets changed before append. Retry with fresh rows.');
    await checkReceipt();
    const end = current.last + batch.length;
    const sheetId = targetSheet.sheetId;
    const requests = [];
    if (end > gridRows) requests.push({ appendDimension: { sheetId, dimension: 'ROWS', length: end - gridRows } });
    const span = { sheetId, startRowIndex: current.last, endRowIndex: end, startColumnIndex: 0, endColumnIndex: 11 };
    requests.push({ copyPaste: { source: { ...span, startRowIndex: current.last - 1, endRowIndex: current.last },
      destination: span, pasteType: 'PASTE_FORMAT', pasteOrientation: 'NORMAL' } });
    requests.push({ updateCells: { range: span, fields: 'userEnteredValue', rows: batch.map(row => ({
      values: row.map((cell, i) => !cell ? {} : { userEnteredValue:
        i === 0 && numericId(cell) ? { numberValue: Number(cell) } : { stringValue: cell } })
    })) } });
    // A failed or uncertain Sheets call exits. A retry re-reads IDs before any write.
    data(await tools.mcp__codex_apps__google_drive_batch_update_spreadsheet({ spreadsheet_id: run.target_id, requests }));
    const verified = await ranges(run.target_id, targetTitle, [`A${current.last + 1}:K${end}`]);
    if (batch.some((row, i) => row.some((cell, j) => clean(verified.values[0][i]?.[j]) !== cell))) {
      throw Error('The appended shop rows could not be verified.');
    }
    current = { stamp: verified.stamp, last: end };
    gridRows = Math.max(gridRows, end);
  }

  const verified = await readTarget(gridRows);
  if (verified.stamp !== current.stamp) throw Error('Shop catalog changed before database sync.');
  const observed = new Map();
  for (const { cells } of verified.rows) {
    const id = shopId(cells[0]);
    if (!source.has(id)) continue;
    const entries = observed.get(id) || [];
    entries.push(cells);
    observed.set(id, entries);
  }
  for (const added of add) {
    if (observed.get(added[0])?.length !== 1) throw Error('An appended shop has a duplicate ID. Database sync paused.');
  }
  const storeRows = [];
  for (const [id, entries] of observed) {
    if (entries.length !== 1) continue;
    const [, name, , rawArea, , province, , channel, size, trainer, sale] = entries[0];
    const shopArea = area(rawArea);
    if (!shopArea || !safeValue(name)) continue;
    const facts = source.get(id).filter(row => row.shopArea === shopArea && norm(row.name) === norm(name));
    const confirmedChannel = safeValue(channel) || unique(facts.map(row => row.channel));
    if (!confirmedChannel) continue;
    storeRows.push({ shopId: id, shopName: clean(name), area: shopArea,
      province: safeValue(province) || unique(facts.map(row => row.province)),
      channel: confirmedChannel, channelGroupType: channelGroup(confirmedChannel), shopSize: safeValue(size),
      trainer: safeValue(trainer) || unique(facts.filter(row => row.role === 'trainer').map(row => row.person)),
      sale: safeValue(sale) || unique(facts.filter(row => ['sale','sales'].includes(row.role)).map(row => row.person)) });
  }
  await checkReceipt();
  const [receipt] = await query(`
    with receipt as (${candidateSQL}), locked as materialized (
      select k.value from public.kv_store k cross join receipt r
      where k.key='shopTrainerMap' and r.run_id::text=${literal(run.run_id)}
        and r.target_id=${literal(run.target_id)} and r.target_gid=${literal(run.target_gid)}
        and jsonb_typeof(k.value)='array' for update of k
    ), existing as materialized (
      select x.row, x.position, upper(center_hr_private.shop_owner_id(x.row->>'shopId')) as shop_id,
        center_hr_private.shop_owner_key(x.row->>'shopName') as name,
        center_hr_private.shop_owner_key(x.row->>'area') as area
      from locked l cross join jsonb_array_elements(l.value) with ordinality x(row,position)
    ), existing_names as (
      select name,area,count(*) as n,min(position) as position,bool_and(shop_id='') as missing_id
      from existing group by name,area
    ), incoming as (
      select i, n.position, n.n, n.missing_id
      from jsonb_array_elements(${literal(JSON.stringify(storeRows))}::jsonb) i
      left join existing_names n on n.name=center_hr_private.shop_owner_key(i->>'shopName')
        and n.area=center_hr_private.shop_owner_key(i->>'area')
      where not exists (select 1 from existing x where x.shop_id=i->>'shopId')
    ), changes as (
      select case when n=1 and missing_id then position end as position,
        (i - 'trainer') || jsonb_build_object('id', 'sm_center_' || (i->>'shopId'), 'trainerId',
          coalesce((select min(t->>'id') from public.kv_store c cross join lateral
            jsonb_array_elements(c.value->'trainers') t
            where c.key='config' and trim(upper(t->>'name'))=trim(upper(i->>'trainer'))
              and center_hr_private.shop_owner_key(t->>'region')=center_hr_private.shop_owner_key(i->>'area')
            having count(*)=1), '')) as row
      from incoming i where n is null or (n=1 and missing_id and
        (select count(*) from incoming j where j.position=i.position)=1)
    ), new_data as (
      select coalesce(jsonb_agg(e.row || coalesce((
        select jsonb_object_agg(f.key, f.value)
        from jsonb_each(c.row) f
        where f.key <> 'id' and (f.key='shopId' or coalesce(e.row->>f.key,'')='' or
          (f.key='channelGroupType' and coalesce(e.row->>'channel','')=''))
      ),'{}'::jsonb) order by e.position),'[]'::jsonb) ||
        coalesce((select jsonb_agg(c.row order by c.row->>'shopId') from changes c where c.position is null),'[]'::jsonb) as rows
      from existing e left join changes c on e.position=c.position
    ), written as (
      update public.kv_store k set value=n.rows,updated_at=now()
      from new_data n where k.key='shopTrainerMap' and exists(select 1 from changes)
      returning 1
    )
    select (select count(*) from locked) as locked, (select count(*) from written) as saved,
      count(*) filter (where position is null) as appended, count(*) filter (where position is not null) as repaired
      from changes
  `);
  if (Number(receipt?.locked) !== 1 ||
      Number(receipt.saved) !== Number(Number(receipt.appended) + Number(receipt.repaired) > 0)) {
    throw Error('Database did not acknowledge the shop sync.');
  }
  return { state: 'verified', ...report, sheetAdded: add.length, databaseAdded: Number(receipt.appended),
    databaseRepaired: Number(receipt.repaired) };
}
