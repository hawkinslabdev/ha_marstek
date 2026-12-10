# Social preview

GitHub shows this image when the repository link is shared. Upload it under **Settings** > **General** > **Social preview**.

The image is 1280 × 640 pixels and uses the Inter and Inter Display fonts. Install both fonts before you render it, otherwise the browser falls back to another font.

## Render the image

1. Save the HTML below as `.social/social.html`.
2. From the `.social` folder, run:

   ```bash
   chromium --headless --hide-scrollbars --window-size=1280,640 --screenshot=social.png social.html
   ```

   Google Chrome accepts the same options.
3. Upload `social.png`.

To change the text, edit the `<h1>` and `<p>` elements. Keep each line short enough that the title and the tagline do not wrap.

## Source

```html
<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
*{margin:0;box-sizing:border-box}
html,body{width:1280px;height:640px;overflow:hidden}
body{font-family:"Inter",sans-serif;background:#16191f;color:#f2f2f2;display:flex;align-items:center;padding:0 120px;gap:88px;position:relative}
img{flex:none;width:240px;height:240px}
h1{font-family:"Inter Display","Inter",sans-serif;font-size:72px;font-weight:700;letter-spacing:-.02em;line-height:1.05}
p{font-size:32px;line-height:1.4;color:#a9afb9;margin-top:28px;}
.repo{position:absolute;left:120px;bottom:56px;font-size:22px;color:#6c7380}
</style></head><body>
<img src="../custom_components/marstek_hacs/brand/icon.png" width="240" height="240" alt="">
<div>
  <h1>Marstek for<br>Home Assistant</h1>
  <p>Unofficial integration for Marstek batteries,<br>connected locally over your own network.</p>
</div>
<div class="repo">github.com/hawkinslabdev/ha_marstek</div>
</body></html>
```
