import {browser} from 'k6/browser';
import {check} from 'k6';
export const options={
  scenarios:{local:{executor:'shared-iterations',options:{browser:{type:'chromium'}}}},
  thresholds:{checks:['rate==1']}
};
export default async function(){
  const page=await browser.newPage();
  try {
    await page.setContent('<h1>Offline lab</h1>');
    check(await page.locator('h1').textContent(),{'Chromium DOM': s=>s==='Offline lab'});
  } finally {
    await page.close();
  }
}
