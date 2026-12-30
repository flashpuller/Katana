import { Component } from '@angular/core';
import { LanguagePipe } from '../../language/language-pipe';
import { logoRows } from './logo-rows';

/** The block logo of the terminal: "katana" in an orange gradient, the motto. */
@Component({
  selector: 'mx-logo',
  imports: [LanguagePipe],
  templateUrl: './logo.html',
  styleUrl: './logo.scss',
})
export class Logo {
  protected readonly rows = logoRows('katana');
}
