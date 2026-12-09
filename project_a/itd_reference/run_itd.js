// Runs the Income Tax Department's own calculator code (itdcalc.js, downloaded from
// static.incometax.gov.in) headlessly in a Node VM sandbox.
// Input : path to a JSON array of {id, assYr, is_resident, age, old_slinc, new_slinc,
//          home_loan_interest, ded80c, ded80ccd1b, ded80d}
// Output: JSON array of {id, old:{...}, new:{...}} on stdout.
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const code = fs.readFileSync(path.join(__dirname, 'itdcalc.js'), 'utf8');
const sandbox = {
  console, parseInt, parseFloat, Math, Number, String, Boolean, Array, Object, isNaN,
  window: {}, document: {},
};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);

function runCase(c) {
  const payload = {
    framework: 'estimater',
    assYr: c.assYr,
    oldnewslab: c.regime,
    cStatus: 'IND',
    rstatus: c.is_resident ? 'R' : 'NR',
    age: c.age >= 80 ? 'SSR' : (c.age >= 60 ? 'SR' : 'NM'),
    slinc: c.slinc,
    hpinc: c.hpinc || 0,
    ded80c: c.ded80c || 0,
    ded80ccd1b: c.ded80ccd1b || 0,
    ded80d: c.ded80d || 0,
  };
  const out = sandbox.ItdCalc.AdvCalc.GetTaxCal(payload) || payload;
  return {
    slab_tax: out.GrossTax,
    rebate_87a: out.rebate87A,
    surcharge: out.Surcharge,
    cess: out.ECess,
    total_tax: out.TotalTax,
  };
}

const cases = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const results = cases.map(c => ({
  id: c.id,
  old: runCase({ ...c, regime: 'old', slinc: c.old_slinc, hpinc: -c.home_loan_interest }),
  new: runCase({ ...c, regime: 'new', slinc: c.new_slinc, hpinc: 0 }),
}));
process.stdout.write(JSON.stringify(results));
