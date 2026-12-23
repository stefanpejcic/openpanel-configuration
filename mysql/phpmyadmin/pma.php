<?php

// used and expired links end here, and so does phpMyAdmin when its session is over; index.php would send the browser right back in a loop
function pmaLinkInvalid(): void
{
    http_response_code(403);
    header('Content-Type: text/html; charset=utf-8');
    header('Cache-Control: no-store');
    echo '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex"><title>phpMyAdmin</title></head>'
        . '<body style="font-family:sans-serif;max-width:32rem;margin:15vh auto;padding:0 1rem;line-height:1.5"><h1 style="font-size:1.25rem">This phpMyAdmin link has expired</h1>'
        . '<p>A login link works once and only for a short time. Open phpMyAdmin again from OpenPanel.</p></body></html>';
    exit;
}

// one "<sha256 of the token> <unix time it expires>" per line, a bare token is from a panel older than 2.0.41
function pmaTokenValid(string $file, string $provided): bool
{
    $lines = @file($file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) ?: [];
    foreach ($lines as $line) {
        $parts = explode(' ', trim($line));
        $expires = isset($parts[1]) ? (int) $parts[1] : (int) @filemtime($file) + 120;
        $given = isset($parts[1]) ? hash('sha256', $provided) : $provided;
        if (strlen($parts[0]) >= 32 && hash_equals($parts[0], $given) && $expires >= time()) {
            return true;
        }
    }
    return false;
}

// /home is read-only here, so used tokens are remembered as files in the container; mode x fails when another request was first
function pmaTokenFirstUse(string $token): bool
{
    $dir = sys_get_temp_dir() . '/pma_used';
    if (!is_dir($dir)) {
        @mkdir($dir, 0700);
    }
    foreach (glob($dir . '/*') ?: [] as $old) {
        if ((int) @filemtime($old) < time() - 3600) {
            @unlink($old);
        }
    }
    $f = @fopen($dir . '/' . hash('sha256', $token), 'x');
    if ($f === false) {
        return false;
    }
    fclose($f);
    return true;
}

require_once '/etc/phpmyadmin/config.secret.inc.php';
setcookie('pma_manual_user', '', time() - 3600, '/', '', false, true);

$providedToken = $_GET['token'] ?? '';
$username      = $_GET['user']  ?? '';

if (!is_string($username) || !is_string($providedToken) || $username === '' || $providedToken === '') {
    pmaLinkInvalid();
}

if (!preg_match('/^[a-zA-Z0-9_-]+$/', $username)) {
    pmaLinkInvalid();
}

$tokenFile = '/home/' . $username . '/pma.token';
if (!file_exists($tokenFile)) {
    pmaLinkInvalid();
}

if (!pmaTokenValid($tokenFile, $providedToken)) {
    pmaLinkInvalid();
}

$socketPath = '/home/' . $username . '/sockets/mysqld/mysqld.sock';
if (!file_exists($socketPath)) {
    pmaLinkInvalid();
}

// .env is compose syntax, not INI - parse_ini_file fails on '#' comments containing ( ) ! etc., so read just the one key line by line
$envFile = '/home/' . $username . '/.env';
$mysqlPassword = '';
foreach (@file($envFile, FILE_IGNORE_NEW_LINES) ?: [] as $line) {
    if (preg_match('/^\s*MYSQL_ROOT_PASSWORD\s*=\s*(["\']?)(.*?)\1\s*$/', $line, $m)) {
        $mysqlPassword = $m[2];
    }
}
if (empty($mysqlPassword)) {
    pmaLinkInvalid();
}

// last, so a link isn't used up while MySQL is still starting
if (!pmaTokenFirstUse($providedToken)) {
    pmaLinkInvalid();
}

$serverIndex = 1;
foreach (glob('/home/*/sockets/mysqld/mysqld.sock') as $i => $sock) {
    $sockUser = explode('/', $sock)[2];
    if ($sockUser === $username) {
        $serverIndex = $i + 1;
        break;
    }
}

// the image's /sessions can be missing, then fall back to the temp dir, config.inc.php picks the same so phpMyAdmin finds this session
$sessionPath = session_save_path();
if ($sessionPath === '' || !(is_dir($sessionPath) || @mkdir($sessionPath, 01733, true)) || !is_writable($sessionPath)) {
    session_save_path(sys_get_temp_dir());
}

$sessionName = 'OPENPANEL_PMA_' . strtoupper($username);
session_set_cookie_params(0, '/', '', false, true);
session_name($sessionName);
session_start();

$_SESSION['PMA_single_signon_user']     = 'root';
$_SESSION['PMA_single_signon_password'] = $mysqlPassword;
$_SESSION['PMA_single_signon_host']     = 'localhost';

session_write_close();

setcookie('pma_manual_user', '', time() - 3600, '/', '', false, true);

header("Location: ./index.php?server=" . $serverIndex);
exit;
