# Snuffleupagus

[Snuffleupagus](https://snuffleupagus.readthedocs.io) is a PHP extension that blocks dangerous calls inside PHP itself, for example a web shell running `system()` from an upload folder.

It is **off for every user** and never in the compose template. A user turns it on per PHP version in OpenPanel (module `php_snuffleupagus`, if the admin allows it), and OpenPanel then adds the mounts below to that user's `php-fpm-X.Y` service. Only the php-fpm images, PHP 8.0 and up, are supported. OpenLiteSpeed is not.

## Files

| File | |
|---|---|
| `snuffleupagus_lin_X.Y.so` | the extension, built inside `openpanel/php-fpm:X.Y` by `.github/workflows/update_snuffleupagus.yml` |
| `VERSION` | upstream release the `.so` files were built from |
| `enforce.rules` | OpenPanel rules, "Block" mode. Edit only this file |
| `simulation.rules` | the same rules, "Log only" mode. Generated: `python3 .github/scripts/update_snuffleupagus.py --rules` |
| `enforce.ini`, `simulation.ini` | loads the extension with the rules in this order: `rules.d/*.rules` (Block only), the user's, ours |
| `rules.d/` | server-wide rules from the admin. Only `README.rules` is shipped, any other file here is kept by `opencli update` |
| `LICENSE` | upstream license (LGPL-3.0). Source: `https://github.com/jvoisin/snuffleupagus/tree/<VERSION>` |

## Per user, per PHP version

```yaml
# in php-fpm-8.4 volumes:
- /etc/openpanel/php/snuffleupagus/snuffleupagus_lin_8.4.so:/usr/local/lib/php/extensions/snuffleupagus.so:ro
- /etc/openpanel/php/snuffleupagus:/etc/openpanel/php/snuffleupagus:ro
- /etc/openpanel/php/snuffleupagus/enforce.ini:/usr/local/etc/php/conf.d/zz-snuffleupagus.ini:ro
- ./snuffleupagus/8.4:/etc/snuffleupagus:ro
```

- On or off, and the mode, are read from these mounts: no mounts means off, `enforce.ini` means Block, `simulation.ini` means Log only. Changing them takes `podman-compose up -d php-fpm-8.4`, which recreates the container.
- `~/snuffleupagus/8.4/user.rules` holds the user's own rules. It is loaded before ours because Snuffleupagus stops at the first rule that matches, so a user's `.allow()` wins over our `.drop()`. It is a folder mount, not a single file mount, so an edit is seen by the container, and a php-fpm reload (USR2) applies it.
- `rules.d/*.rules` is for the admin: a `.drop()` there adds a rule for every user, an `.allow()` turns off one of ours. It is loaded first, so users can't allow what the admin drops. It is left out of `simulation.ini`, because those rules block and Log only must not. `opencli update` copies this folder over `/etc/openpanel/php/snuffleupagus/` file by file, so files it doesn't ship survive updates; editing `enforce.rules` on a server doesn't.
- `sp.allow_broken_configuration=1`: a broken or missing `user.rules` does not stop PHP. Snuffleupagus logs `Invalid configuration; all Snuffleupagus protections are disabled` and the sites keep working without protection. OpenPanel checks `user.rules` before saving it and shows that state.
- The rules also apply to PHP on the command line inside the container (cron jobs, wp-cli).
- Hits go to the PHP error log (`sp.log_media("php")`), which ends up in `podman logs`. "Log only" is a PHP Warning, "Block" a Fatal error:

  ```
  PHP Warning:  [snuffleupagus][203.0.113.5][disabled_function][simulation] Aborted execution on call of the function 'system', because of the the rule 'Shell command from a file in an upload folder' in /var/www/html/example.com/wp-content/uploads/s.php on line 1
  PHP Warning:  [snuffleupagus][203.0.113.5][eval][simulation] A call to 'exec' was tried in eval. logging it. in /var/www/html/example.com/x.php(1) : eval()'d code on line 1
  PHP Warning:  [snuffleupagus][203.0.113.5][disabled_function][simulation] Aborted execution on call of the function 'putenv', because its argument '$assignment' content (LD_PRELOAD%3D%2Fx) matched the rule 'putenv() of LD_ or GCONV_ variables (disable_functions bypass)' in /var/www/html/example.com/x.php on line 1
  PHP Fatal error:  [snuffleupagus][203.0.113.5][disabled_function][drop] Aborted execution on call of the function 'system', because of the the rule 'Shell command from a file in an upload folder' in /var/www/html/example.com/wp-content/uploads/s.php on line 1
  ```

  Since PHP 8.5 a Fatal error is followed by a stack trace that includes the call's arguments.
- The IP in a log line is the address PHP sees, which is the webserver/proxy in front of it, not the visitor.

## Performance

Measured on WordPress 7.2 with PHP 8.5 (3 rounds of 200 homepage requests): median 110 ms off, 115 ms in both modes. Don't use `function_r()` in these rules: a regex on the function name makes Snuffleupagus check every function call, and our first version with one `function_r("^(system|exec|...)$")` rule made the same page take 240 ms. One `function("...")` rule per function blocks the same calls without that cost.

What else was measured (PHP 8.5, best of 5 runs of a loop that calls a function, a method, `strlen()` and `count()` 3 million times):

| Rules | Time |
|---|---|
| Snuffleupagus off | 255-277 ms |
| loaded, no rules | ~290 ms |
| our rules, Block or Log only | 296-316 ms |
| our rules + `disable_functions=exec,system,...` | ~306 ms |
| our rules + one rule on a class method, the site's own function or a function PHP doesn't have | 825-933 ms |

- The ~10% that is left is Snuffleupagus itself: it always replaces `zend_execute_ex`, whatever the rules are. On a WordPress page that's the 5 ms above. The opcache JIT is off in our images, so it doesn't cost the JIT either.
- Snuffleupagus hooks a built-in function directly and checks nothing else. A rule it can't hook that way (`function_r()`, `Class::method`, a function from the site's code, a function the PHP version doesn't have, a name with capital letters) makes it check every function call. `opencli php-snuffleupagus --check` warns about these.
- `disable_functions` costs nothing extra: the functions are hooked before PHP removes them.
- On PHP 8.5 a `.ret()` rule crashes php-fpm on start when ionCube is loaded, which our compose template always does. `opencli php-snuffleupagus --check` loads ionCube too, so it refuses such rules.
